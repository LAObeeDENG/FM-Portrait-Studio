"""Read a local FM career and export a small sample for portrait trials."""
import argparse
from collections import Counter
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date
from enum import Enum
from hashlib import file_digest
from importlib.metadata import version
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import warnings

PROJECT = Path(__file__).resolve().parents[2] / 'src'
sys.path.insert(0, str(PROJECT))
from mymod.offline_trial import POSITION_LABELS
from mymod.portrayal import VERSION, derive_portrayal

OFFLINE_ROOT = PROJECT / 'local/offline_data'
DEFAULT_OUTPUT = OFFLINE_ROOT / 'save_probes/save_probe.json'
DEFAULT_READER = PROJECT / 'local/tools/offline-reader'


def json_value(value):
    if is_dataclass(value):
        return {field.name: json_value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    return value


def sha256(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def sample_players(players, target_ids=()):
    target_ids = frozenset(target_ids)
    targets = []
    target_moments = {}
    examples = {}
    selections = Counter()
    reasons = Counter()
    roles = Counter()
    fragments = Counter()
    id_counts = Counter(p.unique_id for p in players)
    for player in players:
        position = ' / '.join(POSITION_LABELS.get(code, code) for code in player.natural_positions)
        profile = {'position': position, 'attributes': json_value(player.attributes)}
        portrayal = derive_portrayal({'football_profile': profile}, 'match')
        selected = portrayal['selected']
        selections[selected] += 1
        reasons[portrayal['reason']] += 1
        role = portrayal['role_context']
        roles[role] += 1
        chosen = [part for part in portrayal['segments'] if part['slot'] != 'context']
        fragments.update(part['key'] for part in chosen)
        game_id = player.unique_id
        if not game_id or id_counts[game_id] != 1:
            continue
        if game_id in target_ids:
            targets.append(json_value(player))
            target_moments[game_id] = selected
        if role == 'unknown' or not (player.name and player.club_name):
            continue
        rank = (len(chosen), -game_id)
        if role not in examples or rank > examples[role][0]:
            examples[role] = (rank, player)

    rows = targets + [json_value(player) for _, player in examples.values()
                      if player.unique_id not in target_moments]
    coverage = {
        'version': VERSION, 'style': 'match', 'count': len(players),
        'selected_counts': dict(selections), 'reason_counts': dict(reasons),
        'role_counts': dict(roles), 'fragment_counts': dict(fragments),
        'target_moments': target_moments,
        'role_examples': {role: player.unique_id for role, (_, player) in examples.items()},
        'selection_method': 'Per known role, prefer two independently supported slots among named '
                            'players with clubs and an unambiguous unique_id; break ties by lowest unique_id.',
    }
    return rows, coverage


def probe(path, reader, target_ids=()):
    before = sha256(path)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        with reader.open(path, strict=True) as save:
            info = save.info
            metadata = {
                'game': info.game, 'game_version': info.build.split('+', 1)[0], 'build': info.build,
                'db_version': info.db_version, 'date': json_value(info.game_date),
                'save_name': info.save_name, 'known_build': info.known_build,
                'section_schemas': dict(info.section_schemas),
            }
            players = save.players()
            rows, coverage = sample_players(players, target_ids)
    if sha256(path) != before:
        raise ValueError('读取期间存档内容发生变化。请在存档写完后重试。')
    return {
        'save_path': str(path), 'sha256': before, 'file_bytes': path.stat().st_size,
        'parser_version': version('fmsave'), 'parser_source': 'https://github.com/rhiever/fmsave',
        'strict': True, 'metadata': metadata, 'unchanged_after_read': True,
        'warnings': [{'type': warning.category.__name__, 'message': str(warning.message)}
                     for warning in caught],
        'target_names_by_game_id': {p['unique_id']: p['name'] for p in rows if p['unique_id'] in target_ids},
        'players_count': len(players), 'players': rows,
        'unmatched_or_ambiguous_target_ids': sorted(set(target_ids) - coverage['target_moments'].keys()),
        'portrayal_coverage': coverage,
    }


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as stream:
        temporary = Path(stream.name)
    try:
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description='离线只读解析 FM 存档，并统计各拍摄场景的人数。')
    parser.add_argument('--save', type=Path, required=True, help='输入 .fm 存档')
    parser.add_argument('--player-id', type=int, action='append', default=[], help='额外导出指定人物，可重复传入；默认按位置抽样')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT, help='local/offline_data 下的 JSON 输出文件')
    parser.add_argument('--reader-dir', type=Path, default=DEFAULT_READER, help='fmsave 本地安装目录')
    args = parser.parse_args()
    source = args.save.resolve()
    destination = args.output.resolve()
    if (not destination.is_relative_to(OFFLINE_ROOT.resolve()) or source == destination
            or destination.suffix.lower() != '.json'):
        parser.error('请为输出指定项目 local/offline_data 目录下的单独 .json 文件。')
    reader_dir = args.reader_dir.resolve()
    if not (reader_dir / 'fmsave/__init__.py').is_file():
        parser.error('缺少离线读取器。请运行 python -m pip install -r src/requirements-offline.txt '
                     '--target src/local/tools/offline-reader，或通过 --reader-dir 指定已有目录。')
    sys.path.insert(0, str(reader_dir))
    import fmsave
    try:
        report = probe(source, fmsave, args.player_id)
        write_report(destination, report)
    except (OSError, ValueError, fmsave.FmsaveError) as error:
        parser.exit(1, f'{type(error).__name__}: {error}\n')
    print(f"已读取 {report['players_count']} 条球员记录，导出 {len(report['players'])} 份样本。")
    print(destination)


if __name__ == '__main__':
    main()
