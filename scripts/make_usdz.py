# Coloured AR models: the site's materials, plus the carbon weave (which the web page draws in a shader) as real textures
import bpy, os, json, zipfile, shutil, math, re, traceback
import numpy as np
from mathutils import Vector
from pxr import Usd, UsdShade, Sdf, UsdUtils, UsdGeom
d = os.path.join(os.environ['TEMP'], 'ar'); S = json.load(open(os.path.join(d, 'site_mats.json'))); out = []
cl = lambda s: ''.join(c if c.isalnum() else '_' for c in s)
N = 512; TILE = 0.012                                    # 4 tows of 3 mm: the weave repeats every 12 mm
def weave():                                             # the same 2x2 twill as RobotRig.tsx
    g = (np.arange(N) + .5) / N * 4; x, y = np.meshgrid(g, g); cx, cy = np.floor(x), np.floor(y); fx, fy = x - cx, y - cy
    warp = np.mod(cx + cy, 4) < 2; bulge = np.sin(np.pi * np.where(warp, fy, fx)); return np.where(warp, .55 + .45 * bulge, .2 + .3 * bulge)
def image(name, rgb, srgb):
    im = bpy.data.images.new(name, N, N); im.colorspace_settings.name = 'sRGB' if srgb else 'Non-Color'
    a = np.ones((N, N, 4), np.float32); a[..., :3] = rgb; im.pixels.foreach_set(a.ravel()); p = os.path.join(d, name + '.png'); im.filepath_raw = p; im.file_format = 'PNG'; im.save(); return im
enc = lambda v: np.where(v <= .0031308, v * 12.92, 1.055 * np.power(np.maximum(v, 0), 1 / 2.4) - .055)
for n in ['MantisBot', 'BlackBox', 'StretchBot', 'Shreybot', 'WatneyMKVII', 'WatneyMKVIII']:
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.import_scene.gltf(filepath=os.path.join(d, n + '.glb'))
        objs = [o for o in bpy.data.objects if o.type == 'MESH']; carbon = [m for m in bpy.data.materials if re.search('carbon(?!ate)', m.name, re.I)]
        if n.startswith('Watney'):
            for o in objs:
                bpy.ops.object.select_all(action='DESELECT'); o.select_set(True); bpy.context.view_layer.objects.active = o; bpy.ops.object.shade_smooth_by_angle(angle=math.radians(35))
        faces = 0
        for m in carbon:
            b = next(x for x in m.node_tree.nodes if x.type == 'BSDF_PRINCIPLED'); base = np.array(b.inputs['Base Color'].default_value[:3]); rough = b.inputs['Roughness'].default_value; w = weave()[..., None]
            for sock, im in (('Base Color', image(n + '_carbon_color', enc(base * .6 + .035 * w), True)), ('Roughness', image(n + '_carbon_roughness', np.repeat(np.clip(rough * (1.3 - .6 * w), .12, 1), 3, 2), False))):
                t = m.node_tree.nodes.new('ShaderNodeTexImage'); t.image = im; m.node_tree.links.new(t.outputs['Color'], b.inputs[sock])
        for o in objs:
            idx = {i for i, s in enumerate(o.material_slots) if s.material in carbon}
            if not idx: continue
            me = o.data; uv = (me.uv_layers.active or me.uv_layers.new(name='UVMap')).data; M = o.matrix_world; R = M.to_3x3()
            for f in me.polygons:
                if f.material_index not in idx: continue
                nn = R @ f.normal; k = max(range(3), key=lambda i: abs(nn[i])); a, c = [(1, 2), (0, 2), (0, 1)][k]; faces += 1
                for li in f.loop_indices:
                    p = M @ me.vertices[me.loops[li].vertex_index].co; uv[li].uv = (p[a] / TILE, p[c] / TILE)
        pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]; lo = [min(p[i] for p in pts) for i in range(3)]; hi = [max(p[i] for p in pts) for i in range(3)]
        for o in bpy.data.objects:
            if o.parent is None: o.location = o.location - Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]))
        bpy.context.view_layer.update(); z = os.path.join(d, n + '.usdz')
        if os.path.exists(z): os.remove(z)
        kw = dict(filepath=z, export_materials=True, export_uvmaps=True, export_animation=False, selected_objects_only=False); props = bpy.ops.wm.usd_export.get_rna_type().properties.keys()
        for k, v in dict(generate_preview_surface=True, export_textures_mode='NEW', convert_orientation=True, export_global_forward_selection='NEGATIVE_Z', export_global_up_selection='Y', export_custom_properties=False, export_lights=False, export_cameras=False, convert_world_material=False, root_prim_path='/' + n).items():
            if k in props: kw[k] = v
        bpy.ops.wm.usd_export(**kw)
        w = os.path.join(d, 'x_' + n); shutil.rmtree(w, ignore_errors=True); zipfile.ZipFile(z).extractall(w); f = [q for q in os.listdir(w) if q.endswith(('.usdc', '.usda', '.usd'))][0]
        st = Usd.Stage.Open(os.path.join(w, f)); clear = matte = tex = 0; src = {cl(k): v for k, v in S[n].items()}; notfound = []
        for pr in st.Traverse():
            if not pr.IsA(UsdShade.Material): continue
            v = src.get(pr.GetName()) or next((src[k] for k in src if k.lstrip('_').startswith(pr.GetName().lstrip('_')[:40])), None)
            if not v: notfound.append(pr.GetName()); continue
            for q in Usd.PrimRange(pr):
                s = UsdShade.Shader(q); i = s.GetIdAttr().Get() if s else None
                if i == 'UsdUVTexture':
                    tex += 1
                    for wr in ('wrapS', 'wrapT'): s.CreateInput(wr, Sdf.ValueTypeNames.Token).Set('repeat')
                if i != 'UsdPreviewSurface': continue
                if v['c'][3] < .99: s.CreateInput('opacity', Sdf.ValueTypeNames.Float).Set(float(v['c'][3])); clear += 1
                if any('specular f0.00' in e for e in v['ext']): s.CreateInput('ior', Sdf.ValueTypeNames.Float).Set(1.0); matte += 1
        st.GetRootLayer().Export(os.path.join(w, n + '.usdc')); del st
        if f != n + '.usdc': os.remove(os.path.join(w, f))
        os.remove(z); ok = UsdUtils.CreateNewUsdzPackage(Sdf.AssetPath(os.path.join(w, n + '.usdc')), z)
        out.append(dict(name=n, ok=ok, mb=round(os.path.getsize(z) / 1e6, 1), carbon=[m.name for m in carbon], faces=faces, textures=tex, clear=clear, matte=matte, notfound=notfound, files=[i.filename for i in zipfile.ZipFile(z).infolist()], errs=str(UsdUtils.ComplianceChecker.__name__)))
        ck = UsdUtils.ComplianceChecker(arkit=True); ck.CheckCompliance(z); out[-1]['errs'] = (ck.GetErrors() + ck.GetFailedChecks())[:4]
    except Exception: out.append(dict(name=n, error=traceback.format_exc()[-500:]))
    json.dump(out, open(os.path.join(d, 'op.json'), 'w'))
open(os.path.join(d, 'done.txt'), 'w').write('ok')