"""Read FM27's natural hair LUT and material links; never load or launch FM.

Uses the optional UnityPy already installed for the earlier asset investigation.
This is a development probe, not a runtime dependency or a player-data reader.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2] / 'src'
LUT_ID = -6445340918169509379
LUT_CAB = 'CAB-e46f40fe05b627d91c099bba56e59c3d'
NAMES = ('Black', 'Blonde', 'Brown', 'Grey', 'LightBlonde', 'LightBrown', 'Red', 'Auburn', 'White')
LABELS = ('黑色', '金色', '棕色', '灰色', '浅金色', '浅棕色', '红色', '赤褐色', '白色')
MATERIAL_BUNDLES = ('art-characters-male-hair_assets_hairlongmale_01.bundle',
                    'art-characters-male-facialhair_assets_.bundle',
                    'art-characters-female-facialhair_assets_assets_art_materials_characters_female_hair_facialhair.bundle')


def inspect(game):
    sys.path[:0] = [str(ROOT / '.vendor'), str(ROOT.parent / 'local/tools/unity-assets')]
    try:
        import UnityPy
        from UnityPy.helpers.ResourceReader import get_resource_data
    except ImportError as error:
        raise RuntimeError('This optional probe needs UnityPy in local/tools/unity-assets.') from error

    # The existing Cecil probe reads declarations; it does not execute game code.
    shell = shutil.which('pwsh') or shutil.which('powershell')
    if shell is None:
        raise RuntimeError('PowerShell is required for the read-only metadata check.')
    result = subprocess.run([shell, '-NoProfile', '-File', str(Path(__file__).with_name('inspect_native_appearance.ps1')),
                             '-GameDir', str(game)], capture_output=True)
    if result.returncode:
        raise RuntimeError('Metadata check failed: ' + result.stderr.decode('utf-8', errors='replace')[-1500:])
    text = result.stdout.decode('utf-8', errors='replace')
    section = text.split('SI.Match.HairColour  [', 1)[-1]
    observed = {name: int(value) for name, value in re.findall(r'^([A-Za-z]+)=(\d+)\s*$', section, re.M)}
    if observed != dict(zip(NAMES, range(9))):
        raise ValueError('SI.Match.HairColour declarations differ from the investigated build; review mapping first.')

    base = game / 'fm_Data/StreamingAssets/aa/StandaloneWindows64'
    files = [base / 'art-characters_assets_common.bundle', *(base / name for name in MATERIAL_BUNDLES)]
    hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    env = UnityPy.load(str(files[0]))
    obj = next(o for o in env.objects if o.path_id == LUT_ID)
    tree = obj.read_typetree()
    if (tree['m_Name'], tree['m_Width'], tree['m_Height'], tree['m_Depth'], tree['m_Format'], tree['m_MipCount']) != (
            'CLZ_HAIR_NATURAL_LUT', 128, 32, 2, 3, 1):
        raise ValueError('Natural hair LUT layout changed; no fixed mapping reported.')
    stream = tree['m_StreamData']
    data = get_resource_data(stream['path'], obj.assets_file, stream['offset'], stream['size'])
    if len(data) != 128 * 32 * 2 * 3:
        raise ValueError('Unexpected RGB24 LUT length.')

    def column(index, slice_index=0):
        return b''.join(data[(slice_index * 4096 + row * 128 + index) * 3:
                            (slice_index * 4096 + row * 128 + index) * 3 + 3] for row in range(32))

    if len({column(i) for i in range(9)}) != 9:
        raise ValueError('Expected nine different natural-colour ramps.')
    links = []
    for file in files[1:]:
        material_env = UnityPy.load(str(file))
        matched = []
        for item in material_env.objects:
            if item.type.name != 'Material':
                continue
            material = item.read_typetree()
            textures = dict(material['m_SavedProperties']['m_TexEnvs'])
            ref = textures.get('_LUT', {}).get('m_Texture', {})
            if ref.get('m_PathID') != LUT_ID or not ref.get('m_FileID'):
                continue
            external = item.assets_file.externals[ref['m_FileID'] - 1].path
            if LUT_CAB not in external:
                raise ValueError('LUT path ID matches but external asset does not.')
            matched.append(material['m_Name'])
        if not matched:
            raise ValueError(f'No material links to the investigated LUT: {file.name}')
        links.append({'bundle': file.name, 'material_names': matched, 'lut_cab': LUT_CAB, 'lut_path_id': LUT_ID})

    if any(hashlib.sha256(p.read_bytes()).hexdigest() != hashes[str(p)] for p in files):
        raise ValueError('A source asset changed during inspection.')
    return {'static_only': True, 'player_values_read': False,
            'note': 'Enum names and material/LUT links are local evidence. Mid-row RGB bytes below are texture samples, not final rendered hair. Shader coordinate evidence is recorded separately in hair_colour_native_findings.md.',
            'source_sha256_before_after_equal': hashes, 'enum': observed, 'material_links': links,
            'lut': {'name': tree['m_Name'], 'dimensions': [128, 32, 2], 'format_code': tree['m_Format'],
                    'colour_space_code': tree['m_ColorSpace'], 'sha256': hashlib.sha256(data).hexdigest()},
            'natural_colours': [{'index': i, 'enum': name, 'description': LABELS[i],
                                 'stored_rgb24_at_y16': list(column(i)[48:51]),
                                 'column_sha256': hashlib.sha256(column(i)).hexdigest()}
                                for i, name in enumerate(NAMES)],
            'unsupported': 'Only named natural indices 0..8 are admitted. Padding columns, custom-dye slices, wrapped integers and absent hair/facial hair do not generate colour facts.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-dir', type=Path, required=True)
    args = parser.parse_args()
    report = inspect(args.game_dir)
    target = ROOT / 'local/offline_data/appearance/hair_colour_palette_report.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for row in report['natural_colours']:
        print(f"{row['index']}: {row['enum']} → {row['description']} (stored RGB sample {row['stored_rgb24_at_y16']})")
    print(f'Read-only checks passed; no player data read. Report: {target}')


if __name__ == '__main__':
    main()
