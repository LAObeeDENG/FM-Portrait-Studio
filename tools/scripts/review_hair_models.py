"""Render neutral views of the complete male FM27 portrait hair registry, without a player or FM.

Development-only. Uses the existing local UnityPy/Pillow installation. The
game bundles, textures and review images belong on the user's machine.
"""
import argparse
import json
from math import ceil, cos, floor, radians, sin
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2] / 'src'
sys.path[:0] = [str(ROOT / '.vendor'), str(ROOT.parent / 'local/tools/unity-assets')]
import UnityPy
from PIL import Image, ImageDraw
from UnityPy.helpers.MeshHelper import MeshHandler

REGISTRY = 'PlayerPortraitRenderMale_HairRegistry'
FIELD_REGISTRY = 'NewgenPlayerMale_HairRegistry'
PANELS = (('Front',0,0), ('Three-quarter',45,10), ('Profile',90,0), ('Back',180,0), ('Top',0,90))
SIDE = 344
SCALE = 860


def registries(base):
    bundle = UnityPy.load(str(base / 'characterbuilder_assets_all.bundle'))
    result = {}
    for obj in bundle.objects:
        if obj.type.name != 'MonoBehaviour' or b'HairRegistry' not in obj.get_raw_data()[:180]:
            continue
        name = obj.read().m_Name
        if name in (REGISTRY, FIELD_REGISTRY):
            tree = obj.read_typetree()
            rows = tree['m_headHairs']['m_assets']
            result[name] = {'path_id': obj.path_id, 'assets': [
                {'index': i, 'name': row['m_name'], 'guid': row['m_assetReference']['m_AssetGUID'],
                 'hair_length_enum': row['m_hairLength']} for i, row in enumerate(rows)]}
    return result


def source_routes(base):
    bundles = ('characterbuilder_assets_all.bundle', 'art-characters_assets_male.bundle')
    env = UnityPy.load(*(str(base / name) for name in bundles))
    source, = (o for o in env.objects if o.type.name == 'MonoBehaviour'
               and o.read().m_Name == 'AppearanceDataSources')
    routes = []
    for route in source.read_typetree()['m_dataSources']:
        if route['Name'] not in ('NewgenPlayer_Male_Portrait', 'NewgenPlayer_Male_Match'):
            continue
        guid = route['Assets']['m_AssetGUID']
        definition = env.container[guid].deref()
        tree = definition.read_typetree()
        versions = []
        for item in tree['m_hairRegistries']['m_values']:
            ref = item['m_value']
            cab = definition.assets_file.externals[ref['m_FileID']-1].path.split('/')[-1]
            registry = env.find_file(cab).objects[ref['m_PathID']]
            versions.append({'key': item['m_key'], 'registry': registry.read().m_Name,
                             'registry_path_id': registry.path_id})
        routes.append({'route': route['Name'], 'usage_context': route['UsageContext'],
                       'assets_guid': guid, 'assets_object': tree['m_Name'],
                       'assets_bundle': definition.assets_file.parent.name, 'versions': versions})
    return routes


def resolve_prefabs(base, guids):
    results = {}
    for path in sorted(base.glob('art-characters-male-hair_assets_*.bundle')):
        env = UnityPy.load(str(path))
        for guid in guids.intersection(env.container):
            prefab = env.container[guid]
            results[guid] = {'bundle': path.name, 'prefab': prefab.read().m_Name,
                             'prefab_path_id': prefab.m_PathID}
    if guids - results.keys():
        raise ValueError(f'Unresolved prefabs: {guids - results.keys()}')
    return results


def components(game_object):
    for component in game_object.m_Component:
        value = component.component.read()
        if component.component.type.name == 'Transform':
            for child in value.m_Children:
                yield from components(child.read().m_GameObject.read())
        elif component.component.type.name == 'SkinnedMeshRenderer':
            yield game_object.m_Name, value


def geometry(base, row):
    path = base / row['bundle']
    # This particular prefab references an external shared character material.
    shared = [str(p) for p in base.glob('art-characters-shared-*.bundle')] if row['name'] == 'Short_02' else []
    env = UnityPy.load(str(path), *shared)
    renderers = dict(components(env.container[row['guid']].read()))
    row['renderers'] = list(renderers)
    if not renderers and row['name'] == 'Bald':
        row['mesh'] = None
        return None
    # Short_02's LOD2 references a separate low-detail player shader, while
    # its portrait LOD1 has the actual packed hair-card texture.
    lod = 1 if row['name'] == 'Short_02' else 2
    renderer, = (r for name, r in renderers.items()
                 if name.upper().endswith(f'LOD{lod}') and 'cap' not in name.lower())
    mesh = renderer.m_Mesh.read()
    material_ref, = renderer.m_Materials
    material = material_ref.read()
    texture = dict(material.m_SavedProperties.m_TexEnvs)['_BaseMap'].m_Texture.read()
    handler = MeshHandler(mesh)
    handler.process()
    triangles, = handler.get_triangles()
    row.update(mesh=mesh.m_Name, mesh_path_id=renderer.m_Mesh.m_PathID, lod=lod,
               material=material.m_Name, material_bundle=material_ref.deref().assets_file.parent.name,
               texture=texture.m_Name, triangles=len(triangles))
    return handler, triangles, texture.image.convert('RGBA')


def view(data, angle, elevation, *, scale=SCALE):
    mesh, triangles, texture = data
    a, e = radians(angle), radians(elevation)
    projected = []
    for x, y, z in mesh.m_Vertices:
        depth = x*sin(a) + z*cos(a)
        projected.append((x*cos(a) - z*sin(a), y*cos(e) - depth*sin(e), depth*cos(e) + y*sin(e)))
    # Keep every model at the same scale. Recenter each silhouette so the
    # longer hair and high buns fit all five views without clipping.
    xs, ys, _ = zip(*projected)
    cx, cy = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2
    if max(max(xs)-min(xs),max(ys)-min(ys))*scale > SIDE-4:
        raise ValueError('Hair exceeds common review frame')
    positions = [(SIDE/2+(x-cx)*scale, SIDE/2-(y-cy)*scale, z) for x,y,z in projected]
    light = [max(0, min(1, .55 + .45*(-.32*x + .85*y + .41*z)))
             for x, y, z, *_ in mesh.m_Normals]
    uv = mesh.m_UV0
    tex = texture.load()
    w, h = texture.size
    img = Image.new('RGB', (SIDE, SIDE), '#e0e4e6')
    pixels = img.load()
    zbuffer = [-float('inf')] * (SIDE * SIDE)
    for i, j, k in triangles:
        (x0,y0,z0), (x1,y1,z1), (x2,y2,z2) = (positions[t] for t in (i,j,k))
        area = (x1-x0)*(y2-y0) - (x2-x0)*(y1-y0)
        if abs(area) < .00001:
            continue
        for y in range(max(0, floor(min(y0,y1,y2))), min(SIDE, ceil(max(y0,y1,y2)))):
            for x in range(max(0, floor(min(x0,x1,x2))), min(SIDE, ceil(max(x0,x1,x2)))):
                u = ((x+.5-x0)*(y2-y0) - (y+.5-y0)*(x2-x0))/area
                v = ((x1-x0)*(y+.5-y0) - (y1-y0)*(x+.5-x0))/area
                t = 1 - u - v
                if min(t,u,v) < 0:
                    continue
                z = t*z0 + u*z1 + v*z2
                index = y*SIDE + x
                if z <= zbuffer[index]:
                    continue
                s0 = t*uv[i][0] + u*uv[j][0] + v*uv[k][0]
                s1 = t*uv[i][1] + u*uv[j][1] + v*uv[k][1]
                tone, _, _, alpha = tex[int(s0*w)%w, h-1-int(s1*h)%h]
                if alpha < 100:
                    continue
                intensity = int(25 + (.35 + .65*(t*light[i]+u*light[j]+v*light[k])) * tone * .8)
                pixels[x,y] = (intensity,)*3
                zbuffer[index] = z
    return img


def strip(row, model):
    sheet = Image.new('RGB', (len(PANELS)*SIDE, SIDE+28), 'white')
    draw = ImageDraw.Draw(sheet)
    for i,(label,yaw,pitch) in enumerate(PANELS):
        x = i*SIDE
        draw.text((x+6,7), f"{row['index']:02}  {row['name']} | {label}", fill='black')
        if model is None:
            draw.rectangle((x,28,x+SIDE-1,27+SIDE),fill='#e0e4e6')
            draw.text((x+90,28+SIDE//2),'MaleBald: no hair mesh', fill='#43494a')
        else:
            sheet.paste(view(model,yaw,pitch),(x,28))
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT/'local/offline_data/appearance/hair_models/full')
    args = parser.parse_args()
    base = args.game_dir/'fm_Data/StreamingAssets/aa/StandaloneWindows64'
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    tables = registries(base)
    rows = tables[REGISTRY]['assets']
    field = {r['name']:r for r in tables[FIELD_REGISTRY]['assets']}
    prefabs = resolve_prefabs(base, {r['guid'] for r in rows+list(field.values())})
    variants = []
    for row in rows:
        row.update(prefabs[row['guid']], preview=row['name']+'.png')
        alt = field[row['name']]['guid']
        if alt != row['guid']:
            variants.append({'name':row['name'], 'portrait_guid':row['guid'],
                             'portrait_prefab_path_id':row['prefab_path_id'],
                             'field_guid':alt, **prefabs[alt]})
    index = {'reviewed_build': '27.1.1.2511875', 'source_directory':str(base),
             'registry_bundle':'characterbuilder_assets_all.bundle', 'registry': REGISTRY,
             'registry_path_id':tables[REGISTRY]['path_id'], 'field_registry': FIELD_REGISTRY,
             'source_routes':source_routes(base),
             'field_registry_path_id':tables[FIELD_REGISTRY]['path_id'], 'different_field_prefabs': variants,
             'review': 'Neutral technical views of the bare head-hair mesh only; +Z front, common orthographic scale, grayscale packed texture with approximate opacity cutoff 100/255. No face, game shader, player colour or hat.',
             'views':[v[0] for v in PANELS], 'entries':rows}
    page = []
    for row in rows:
        model = geometry(base, row)
        sheet = strip(row, model)
        sheet.save(out/row['preview'])
        page.append(sheet.resize((1180, round(sheet.height*1180/sheet.width)), Image.Resampling.LANCZOS))
        if len(page) == 4 or row is rows[-1]:
            w,h = page[0].size
            contact = Image.new('RGB',(w,h*len(page)),'white')
            for i,photo in enumerate(page):
                contact.paste(photo,(0,h*i))
            page_name = f"contact-{row['index']//4+1:02}.png"
            contact.save(out/page_name)
            print(page_name, row['name'], flush=True)
            page.clear()
    (out/'registry.json').write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__ == '__main__':
    main()
