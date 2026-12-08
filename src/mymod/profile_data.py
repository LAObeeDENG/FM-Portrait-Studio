"""Merge observed profile fields without turning manual additions into game facts."""
from copy import deepcopy
from datetime import date
import re
import unicodedata
from .hair_models import observed_style
from .models import age_on


def silhouette_evidence(uid):
    return f'Person.UniqueId={uid};PersonPicture.PersonImage=person_default'


def matches_newgen_resource(uid, evidence):
    return (re.fullmatch(r'[1-9][0-9]{0,18}', uid) is not None and evidence in (
        'PersonPicture.PersonImage.m_imageAddressableID=newgen_' + uid,
        'SI.UI.Image.m_imageAddressableID=newgen_' + uid,
    ))


SCALARS = {'age', 'date_of_birth', 'save_date', 'nationality', 'club', 'gender'}
APPEARANCE_DETAILS = {'eye_colour', 'facial_hair', 'facial_hair_style', 'facial_hair_colour', 'skin_details'}
APPEARANCE = {'height_cm', 'weight_kg', 'skin_colour', 'hair_colour', 'hair_length', 'hair_style', 'body_type'} | APPEARANCE_DETAILS
FOOTBALL = {'position', 'style', 'role', 'traits', 'preferred_foot', 'attributes'}

# Keep the displayed attribute name in the profile and provenance. These keys
# are only for matching successive readings in different languages and rules.
ATTRIBUTE_LABELS = {
    'acceleration': '爆发力', 'agility': '灵活', 'balance': '平衡', 'jumping_reach': '弹跳',
    'natural_fitness': '体质', 'pace': '速度', 'stamina': '耐力', 'strength': '强壮',
    'aggression': '侵略性', 'anticipation': '预判', 'bravery': '勇敢', 'composure': '镇定',
    'concentration': '集中', 'decisions': '决断', 'determination': '意志力', 'flair': '才华',
    'leadership': '领导力', 'off_the_ball': '无球跑动', 'positioning': '防守站位', 'teamwork': '团队合作',
    'vision': '视野', 'work_rate': '工作投入', 'corners': '角球', 'crossing': '传中',
    'dribbling': '盘带', 'finishing': '射门', 'first_touch': '停球', 'free_kick_taking': '任意球',
    'heading': '头球', 'long_shots': '远射', 'long_throws': '界外球', 'marking': '盯人',
    'passing': '传球', 'penalty_taking': '罚点球', 'tackling': '抢断', 'technique': '技术',
    'reflexes': '反应',
}
_ALIASES = {chinese: key for key, chinese in ATTRIBUTE_LABELS.items()}
_ALIASES.update({'启动速度': 'acceleration', '灵活性': 'agility', '反应能力': 'reflexes'})
_ATTRIBUTE_PATH = 'football_profile.attributes.'
_SCORE = re.compile(r'([1-9]|1[0-9]|20)(?:\s*[-–—−~～至]\s*([1-9]|1[0-9]|20))?')
_UNKNOWN = {'', '-', '--', '–', '—', '?', '未知', '未侦察', '未考察', 'unknown', 'n/a'}


def appearance_text(value):
    """Keep decoded appearance text; raw enum numbers are not visual descriptions."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.casefold() in _UNKNOWN or re.fullmatch(r'[+-]?\d+(?:\.\d+)?', value):
        return None
    return value or None


def attribute_key(label):
    """Compare English UI labels, snake_case keys and known Chinese labels."""
    if not isinstance(label, str):
        return ''
    name = unicodedata.normalize('NFKC', label).strip().casefold()
    name = re.sub(r'[\s_-]+', '_', name)
    return _ALIASES.get(name, name)


def attribute_range(value):
    """Return inclusive FM score bounds, or None for unknown or invalid data."""
    if type(value) not in (int, str):
        return None
    match = _SCORE.fullmatch(str(value).strip())
    if not match:
        return None
    lower = int(match[1])
    upper = int(match[2] or match[1])
    return (lower, upper) if lower <= upper else None


def existing_field_path(player, path):
    """Keep the field and source under one spelling when the UI language changes."""
    if not path.startswith(_ATTRIBUTE_PATH):
        return path
    label = path[len(_ATTRIBUTE_PATH):]
    attributes = player.get('football_profile', {}).get('attributes') or {}
    if not isinstance(attributes, dict) or label in attributes:
        return path
    target = attribute_key(label)
    aliases = [name for name in attributes if attribute_key(name) == target]
    return _ATTRIBUTE_PATH + aliases[0] if len(aliases) == 1 else path


def leaves(data, prefix=''):
    for key, value in data.items():
        path = prefix + key
        if isinstance(value, dict):
            yield from leaves(value, path + '.')
        else:
            yield path, value


def get_path(data, path):
    if path.startswith(_ATTRIBUTE_PATH):
        attributes = data.get('football_profile', {}).get('attributes') or {}
        return attributes.get(path[len(_ATTRIBUTE_PATH):]) if isinstance(attributes, dict) else None
    for part in path.split('.'):
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def set_path(data, path, value):
    if path.startswith(_ATTRIBUTE_PATH):
        football = data.setdefault('football_profile', {})
        if football.get('attributes') is None:
            football['attributes'] = {}
        attributes = football['attributes']
        if not isinstance(attributes, dict):
            raise ValueError('现有足球属性格式无效，请先核对该球员资料。')
        attributes[path[len(_ATTRIBUTE_PATH):]] = value
        return
    parts = path.split('.')
    for part in parts[:-1]:
        data = data.setdefault(part, {})
    data[parts[-1]] = value


def _attribute_values(attributes):
    if not isinstance(attributes, dict):
        raise ValueError('足球属性应按“属性名称 → 数值或侦察区间”填写。')
    values = {}
    seen = {}
    for label, value in attributes.items():
        if not isinstance(label, str) or not label.strip() or len(label) > 300:
            raise ValueError('足球属性名称无效。')
        if value is None or isinstance(value, str) and value.strip().casefold() in _UNKNOWN:
            value = None
        bounds = attribute_range(value)
        if value is not None and bounds is None:
            raise ValueError(f'{label} 必须为 1 到 20 的整数或从小到大的侦察区间。')
        key = attribute_key(label)
        if key in seen:
            if seen[key] != bounds:
                raise ValueError(f'{label} 与同一属性的另一项读数冲突。')
            continue
        seen[key] = bounds
        values[label] = value
    return values


def profile_values(raw):
    if not isinstance(raw, dict):
        raise ValueError('人物资料快照必须为对象。')
    if set(raw) - (SCALARS | {'appearance', 'football_profile', 'provenance', 'is_newgen', 'portrait_target_id', 'portrait_evidence'}):
        raise ValueError('资料快照包含未支持的字段。')
    result = {k: v for k, v in raw.items() if k in SCALARS}
    if isinstance(result.get('age'), str) and result['age'].isdigit():
        result['age'] = int(result['age'])
    for field, allowed in (('appearance', APPEARANCE), ('football_profile', FOOTBALL)):
        value = raw.get(field, {})
        if not isinstance(value, dict) or set(value) - allowed:
            raise ValueError(f'{field} 含有未支持的资料项。')
        result[field] = deepcopy(value)
    for field in APPEARANCE_DETAILS & result['appearance'].keys():
        value = result['appearance'][field]
        if value is not None and not isinstance(value, str):
            raise ValueError(f'appearance.{field} 应为已解释的外貌文字，不能填写原始编码。')
        result['appearance'][field] = appearance_text(value)
    football = result['football_profile']
    if football.get('attributes') is None:
        football.pop('attributes', None)
    else:
        football['attributes'] = _attribute_values(football['attributes'])
    for field in ('role', 'position', 'style', 'preferred_foot'):
        if football.get(field) is not None and not isinstance(football[field], str):
            raise ValueError(f'football_profile.{field} 应为文字。')
    traits = football.get('traits')
    if traits is not None:
        if isinstance(traits, str):
            traits = [traits] if traits.strip() else []
        if not isinstance(traits, list) or any(not isinstance(t, str) or not t.strip() or len(t) > 300 for t in traits):
            raise ValueError('球员习惯应为一条文字或多条文字的列表。')
        football['traits'] = list(dict.fromkeys(t.strip() for t in traits))
    for key in SCALARS:
        if isinstance(result.get(key), dict):
            raise ValueError(f'{key} 应为单个资料值。')
    if any(isinstance(value, dict) for value in result['appearance'].values()):
        raise ValueError('外貌字段应分别填写单个资料值。')
    for path, value in leaves(result):
        if value is None or value == '' or path == 'football_profile.traits':
            continue
        if not isinstance(value, (str, int, float)) or isinstance(value, bool) or len(str(value)) > 300:
            raise ValueError(f'{path} 必须为简短的真实资料值。')
    for field, maximum in (('height_cm', 260), ('weight_kg', 350)):
        value = result['appearance'].get(field)
        if value not in (None, ''):
            try:
                number = float(value)
                if not 0 < number <= maximum:
                    raise ValueError()
            except (ValueError, TypeError) as error:
                raise ValueError(f'{field} 数值无效。') from error
            result['appearance'][field] = int(number) if number.is_integer() else number
    return result


def merge_observed(player, raw, stamp, *, include_scores=False):
    values = profile_values(raw)
    result = deepcopy(player)
    sources = result.setdefault('provenance', {}).setdefault('fields', {})
    provenance = raw.get('provenance') or {}
    if not isinstance(provenance, dict):
        raise ValueError('资料字段来源格式无效。')
    incoming = provenance.get('fields', {})
    if not isinstance(incoming, dict):
        raise ValueError('资料字段来源格式无效。')
    for input_path, value in leaves(values):
        path = existing_field_path(result, input_path)
        previous = get_path(result, path)
        previous_source = sources.get(path, {}).get('source')
        metadata = incoming.get(input_path, {})
        derived_style = (path in ('appearance.hair_style', 'appearance.facial_hair_style') and isinstance(metadata, dict)
                         and metadata.get('source') == 'derived')
        if path == 'appearance.facial_hair_style' and not derived_style:
            continue
        if derived_style:
            reading = observed_style(value, metadata, raw, str(player['player_id']).removeprefix('r-'), path)
            if reading is None:
                continue
            value, metadata = reading
        if value is None or value == '':
            unmapped_style = (value is None and derived_style and previous_source == 'derived'
                              and isinstance(metadata.get('evidence'), str) and metadata['evidence'].strip())
            if previous is None or not (path.startswith(_ATTRIBUTE_PATH) or unmapped_style):
                continue
        if path != 'save_date':
            if not previous_source and result.get('source') == 'user_provided' and previous not in (None, '', []):
                previous_source = 'user_provided'
            if previous_source == 'user_provided':
                continue
            if previous_source == 'game_screen' and previous != value:
                if not path.startswith(_ATTRIBUTE_PATH) or attribute_range(previous) != attribute_range(value):
                    continue
        set_path(result, path, value)
        if not isinstance(metadata, dict):
            raise ValueError('资料字段来源格式无效。')
        evidence = metadata.get('evidence', '原生球员资料页读取')
        sources[path] = {'source': 'derived' if derived_style else 'game_read',
                         'evidence': str(evidence)[:500], 'observed_at': stamp}
    if raw.get('portrait_target_id') is not None:
        target = str(raw['portrait_target_id'])
        identity = str(player['player_id']).removeprefix('r-')
        evidence = raw.get('portrait_evidence')
        if (not re.fullmatch(r'(?:r-)?[1-9][0-9]{0,18}', target) or target.removeprefix('r-') != identity
                or not isinstance(evidence, str) or not evidence.strip()
                or not isinstance(raw.get('is_newgen'), bool) or target.startswith('r-') != raw['is_newgen']):
            raise ValueError('头像资源证据与当前球员 ID 不一致。')
        if raw['is_newgen'] and not matches_newgen_resource(identity, evidence):
            raise ValueError('随机人标记必须来自当前人物的 newgen 头像资源。')
        if not raw['is_newgen'] and evidence not in (
                f'Person.UniqueId={identity};Person.Regenerated=false',
                silhouette_evidence(identity),
                'SI.UI.Image.m_imageAddressableID=person_' + identity):
            raise ValueError('数字头像目标须核对当前人物的真人标记、照片或默认剪影。')
        # A numeric target must never replace a known newgen binding.
        known_newgen = player.get('is_newgen') or player.get('portrait_target_id') == 'r-' + identity
        if raw['is_newgen'] or not known_newgen:
            result.update(portrait_target_id=target, portrait_evidence=evidence[:500], is_newgen=raw['is_newgen'])
            sources['is_newgen'] = {'source': 'game_read', 'evidence': evidence[:500], 'observed_at': stamp}
            sources['portrait_target_id'] = deepcopy(sources['is_newgen'])
    return (result, values['football_profile'].get('attributes', {})) if include_scores else result


def current_prompt_player(player, profile, scores, saved=None, save_date=None):
    """Use the current page for team, position and visible scores while retaining known appearance."""
    football = profile.get('football_profile', {})
    attributes = {k: v for k, v in scores.items() if v is not None}
    position = football.get('position')
    if isinstance(position, str) and position.strip().casefold() in _UNKNOWN:
        position = None
    club = profile.get('club')
    if isinstance(club, str) and club.strip().casefold() in _UNKNOWN:
        club = None
    current = {**player['football_profile'], 'position': position, 'attributes': attributes}
    if not current['position']:
        current['role'] = football.get('role')
    provenance = player['provenance']
    sources = {k: v for k, v in provenance['fields'].items()
               if k not in ('club', 'football_profile.position') and not k.startswith(_ATTRIBUTE_PATH)}
    visible = {'club': club, 'football_profile.position': current['position'],
               **{_ATTRIBUTE_PATH + k: v for k, v in attributes.items()}}
    if not current['position']:
        sources.pop('football_profile.role', None)
        visible['football_profile.role'] = current['role']
    raw_sources = (profile.get('provenance') or {}).get('fields', {})
    for path, value in visible.items():
        if value is not None:
            metadata = raw_sources.get(path, {})
            if not isinstance(metadata, dict):
                raise ValueError('资料字段来源格式无效。')
            evidence = metadata.get('evidence', '原生球员资料页读取')
            sources[path] = {'source': 'game_read', 'evidence': str(evidence)[:500],
                             'observed_at': provenance['runtime_observation']['observed_at']}
    snapshot = {**player, 'club': club, 'football_profile': current, 'kit_reference': {},
                'provenance': {**provenance, 'fields': sources}}
    if saved:
        _fill_saved_profile(snapshot, saved, profile.get('save_date') or save_date, profile.get('age'))
    return snapshot


def _fill_saved_profile(player, saved, live_date, live_age):
    """Fill only the request. Saved birthdays must never become independent career witnesses."""
    fields = player['provenance']['fields']

    def record(path, column):
        fields[path] = {'source': 'game_read', 'evidence': f"已核对存档 {saved['save_date']} · {column}"}

    if not player['appearance'].get('height_cm') and saved.get('height_cm'):
        player['appearance'] = {**player['appearance'], 'height_cm': saved['height_cm']}
        record('appearance.height_cm', 'Player.height_cm')
    if not player['football_profile'].get('position') and saved.get('position'):
        player['football_profile']['position'] = saved['position']
        record('football_profile.position', 'Player.natural_positions')

    if live_age or fields.get('age', {}).get('source') in ('user_provided', 'game_screen'):
        return
    birthday = player.get('date_of_birth') or saved.get('date_of_birth')
    current = live_date or saved.get('save_date')
    if not birthday or not current:
        return
    age = age_on(date.fromisoformat(birthday), date.fromisoformat(current))
    if not 0 <= age <= 100:
        return
    if not player.get('date_of_birth'):
        record('date_of_birth', 'Player.birth_date')
    if not live_date:
        record('save_date', 'SaveInfo.game_date')
    player.update(date_of_birth=birthday, save_date=current, age=age, age_basis='按存档日期与出生日期计算')
    mark_derived_age(player)


def mark_derived_age(player):
    if player.get('save_date') and player.get('date_of_birth'):
        player.setdefault('provenance', {}).setdefault('fields', {})['age'] = {
            'source': 'derived', 'inputs': ['date_of_birth', 'save_date'],
            'evidence': '按存档日期与出生日期计算，不使用电脑日期。'}
    return player
