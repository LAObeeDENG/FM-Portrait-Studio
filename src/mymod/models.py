"""Identity and provenance shared by all adapters."""
from copy import deepcopy
from datetime import date
import hashlib
import json
import re

SOURCES = {'synthetic', 'user_provided', 'game_read'}


def age_on(born, current):
    return current.year - born.year - ((current.month, current.day) < (born.month, born.day))


def _text(value, label, limit=200):
    if value is None or value == '':
        return None
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError(f'{label} 必须是文字或整数。')
    value = str(value).strip()
    if len(value) > limit:
        raise ValueError(f'{label} 过长（最多 {limit} 字符）。')
    return value or None


def normalize_player(raw, *, allow_game_read=False):
    if not isinstance(raw, dict):
        raise ValueError('球员资料必须是 JSON 对象。')
    player = deepcopy(raw)
    source = player.get('source', 'user_provided')
    if source not in SOURCES or (source == 'game_read' and not allow_game_read):
        raise ValueError('手动录入应标记为 user_provided，不能声称已从游戏读取。')
    player['source'] = source
    for field in ('name', 'game_version', 'save_context', 'player_id', 'save_date',
                  'date_of_birth', 'nationality', 'club', 'gender'):
        player[field] = _text(player.get(field), field, 300 if field == 'save_context' else 120)
    for field in ('appearance', 'football_profile', 'kit_reference', 'provenance'):
        value = player.get(field) or {}
        if not isinstance(value, dict):
            raise ValueError(f'{field} 必须是 JSON 对象。')
        player[field] = value
    # Read evidence grows with visible attributes and is not player-authored content.
    # Keep it intact, but exclude the two system records from the content budget.
    content = {**player, 'provenance': {k: v for k, v in player['provenance'].items()
                                      if k not in ('fields', 'runtime_observation')}}
    if len(json.dumps(content, ensure_ascii=False)) > 20000:
        raise ValueError('单名球员资料过长。')
    parsed = {}
    for field in ('save_date', 'date_of_birth'):
        if player[field]:
            try:
                parsed[field] = date.fromisoformat(player[field])
            except ValueError as exc:
                raise ValueError(f'{field} 应使用 YYYY-MM-DD。') from exc
    supplied_age = player.get('age')
    if supplied_age is not None and supplied_age != '':
        if isinstance(supplied_age, bool) or not str(supplied_age).isdigit():
            raise ValueError('年龄必须是整数。')
        supplied_age = int(supplied_age)
        if not 0 <= supplied_age <= 100:
            raise ValueError('年龄须在 0～100 岁之间。')
    else:
        supplied_age = None
    if len(parsed) == 2:
        born, now = parsed['date_of_birth'], parsed['save_date']
        age = age_on(born, now)
        if not 0 <= age <= 100:
            raise ValueError('出生日期与存档日期不匹配。')
        player['age'] = age
        player['age_basis'] = '按存档日期与出生日期计算'
    else:
        player['age'] = supplied_age
        player['age_basis'] = ('未知' if supplied_age is None else
                               {'synthetic': '示例设定', 'user_provided': '用户提供；尚未按存档日期核验',
                                'game_read': '游戏读取；尚未按存档日期与生日复算'}[source])
    if source == 'synthetic':
        example_id = _text(player.get('example_id') or player.get('key'), 'example_id')
        if not example_id or not re.fullmatch(r'[a-zA-Z0-9_-]{1,60}', example_id):
            raise ValueError('示例编号无效。')
        player['key'] = example_id
        player['name'] = player['name'] or f'示例球员 {example_id.removeprefix("demo-").upper()}'
        player['player_id'] = None
        player['game_version'] = None
        player['save_context'] = None
    else:
        if not all(player[field] for field in ('name', 'game_version', 'save_context', 'player_id')):
            raise ValueError('真实人物至少需要姓名、游戏版本、存档上下文和人物 ID；尚未知晓时请先使用示例。')
        if not re.fullmatch(r'(?:r-)?[0-9]{1,20}', player['player_id']):
            raise ValueError('人物 ID 应是数字或 r-加数字；请从游戏核对，勿填姓名。')
        identity = [player[field] for field in ('game_version', 'save_context', 'player_id')]
        player['key'] = 'p-' + hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:20]
        player['provenance'].setdefault('record', '用户手工录入，尚未通过游戏读取验证' if source == 'user_provided' else '游戏读取')
    player.pop('accepted_portrait', None)
    return player
