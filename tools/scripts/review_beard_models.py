"""Inspect the local FM27 male portrait facial-hair prefabs and render their actual LOD1 layers."""
import argparse
import json
from pathlib import Path

from review_hair_models import (FIELD_REGISTRY, REGISTRY, ROOT, SIDE, Image, ImageDraw,
                                MeshHandler, UnityPy, components, source_routes, view)


def tables(base):
    env = UnityPy.load(str(base / 'characterbuilder_assets_all.bundle'))
    result = {}
    for obj in env.objects:
        if obj.type.name != 'MonoBehaviour' or b'HairRegistry' not in obj.get_raw_data()[:180]:
            continue
        name = obj.read().m_Name
        if name in (REGISTRY, FIELD_REGISTRY):
            entries = obj.read_typetree()['m_facialHairs']['m_assets']
            result[name] = [{'index': i, 'name': item['m_name'], 'length': item['m_length'],
                             'guid': item['m_assetReference']['m_AssetGUID']} for i, item in enumerate(entries)]
    return result


def layer_preview(renderer, *, cap):
    mesh = renderer.m_Mesh.read()
    handler = MeshHandler(mesh)
    handler.process()
    triangles, = handler.get_triangles()
    material, = renderer.m_Materials
    material = material.read()
    texture = dict(material.m_SavedProperties.m_TexEnvs)['_BaseMap'].m_Texture.read()
    pixels = texture.image.convert('RGBA')
    # Stubble uses packed RGB on a shared opaque face cap. Show the spatial
    # pattern of the blue channel, with high values dark, for all three variants.
    # This is a texture diagnostic, not a simulation of FM's skin shader.
    if cap:
        blue = pixels.getchannel('B').point(lambda value: 255-value)
        pixels = Image.merge('RGBA', (blue, blue, blue, pixels.getchannel('A')))
    metadata = {'mesh': mesh.m_Name, 'mesh_path_id': renderer.m_Mesh.m_PathID,
                'material': material.m_Name, 'texture': texture.m_Name, 'triangles': len(triangles),
                'layer': 'face cap (inverted B)' if cap else 'hair cards (base texture and alpha)'}
    return metadata, (handler, triangles, pixels)


def render(env, row, out):
    ref = env.container[row['guid']]
    prefab = ref.read()
    row.update(prefab=prefab.m_Name, prefab_path_id=ref.m_PathID,
               bundle=ref.deref().assets_file.parent.name, layers=[])
    renderers = list(components(prefab))
    selected = [(n, r) for n, r in renderers if n.endswith('LOD1')]
    if not selected and (row['name'] != 'None' or renderers):
        raise ValueError(f"Missing expected rendered layers: {row['name']}")
    sheet = Image.new('RGB', (3*SIDE, max(len(selected), 1)*(SIDE+24)), '#e0e4e6')
    draw = ImageDraw.Draw(sheet)
    for i, (name, renderer) in enumerate(selected):
        layer, model = layer_preview(renderer, cap=name.startswith('Cap'))
        row['layers'].append(layer)
        top = i*(SIDE+24)
        for j, (label, yaw) in enumerate((('Front', 0), ('Three-quarter', 45), ('Profile', 90))):
            x = j*SIDE
            draw.text((x+5, top+4), f"{row['index']} {row['name']} | {label} | {layer['layer']}", fill='black')
            sheet.paste(view(model, yaw, 0, scale=1750), (x, top+24))
    if not selected:
        draw.text((8,10), f"0 None | {prefab.m_Name} | no renderer", fill='black')
    row['preview'] = f"{row['index']:02}-{row['name'].replace(' ', '_')}.png"
    sheet.save(out / row['preview'])
    return sheet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=ROOT/'local/offline_data/appearance/beard_models')
    args = parser.parse_args()
    base = args.game_dir/'fm_Data/StreamingAssets/aa/StandaloneWindows64'
    out = args.output
    out.mkdir(exist_ok=True, parents=True)
    registries = tables(base)
    rows = registries[REGISTRY]
    same_field_entries = rows == registries[FIELD_REGISTRY]
    env = UnityPy.load(*(str(p) for pattern in ('art-characters-male-facialhair_assets_*.bundle',
                                                'art-characters-shared-*.bundle') for p in base.glob(pattern)))
    for start in range(0, len(rows), 5):
        sheets = []
        for row in rows[start:start+5]:
            sheet = render(env, row, out)
            sheets.append(sheet.resize((780, round(780*sheet.height/sheet.width)), Image.Resampling.LANCZOS))
        contact = Image.new('RGB', (780, sum(i.height for i in sheets)), 'white')
        y = 0
        for img in sheets:
            contact.paste(img, (0,y))
            y += img.height
        contact.save(out / f'contact-{start//5+1:02}.png')
    index = {'build': '27.1.1.2511875', 'registry': REGISTRY, 'table': 'FacialHairTable',
             'source_routes': source_routes(base), 'field_matches_name_guid_length_index': same_field_entries,
             'entries': rows}
    (out/'registry.json').write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
