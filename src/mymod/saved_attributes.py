"""Public FM attributes from one confirmed, read-only save snapshot."""

from importlib.metadata import version
from pathlib import Path
import warnings

from .careers import probe_career
from .profile_data import ATTRIBUTE_LABELS

# The format exists only in memory. Zero marks a missing or invalid FM score.
_SCORE_KEYS = tuple(ATTRIBUTE_LABELS)


def _fingerprint(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def index_players(players):
    rows = {}
    for player in players:
        if not player.unique_id:
            continue
        uid = str(player.unique_id)
        if uid in rows:
            rows[uid] = None  # Even an equal birthday cannot disambiguate duplicate game IDs.
            continue
        scores = bytearray()
        for key in _SCORE_KEYS:
            value = getattr(player.attributes, key, None)
            scores.append(value if type(value) is int and 1 <= value <= 20 else 0)
        birthday = player.birth_date.isoformat() if player.birth_date else None
        rows[uid] = (birthday, bytes(scores))
    return rows


def read_attribute_index(save_path, snapshot_id):
    path = Path(save_path)
    before = _fingerprint(path)
    # The career probe locates the bundled reader and checks the identifying members.
    probe = probe_career(path)
    if probe['snapshot_id'] != snapshot_id:
        raise ValueError('文件与已确认的生涯快照不符。')
    import fmsave

    with warnings.catch_warnings():
        warnings.simplefilter('ignore', fmsave.UnknownBuildWarning)
        with fmsave.open(path, strict=True) as save:
            rows = index_players(save.players())
    if before != _fingerprint(path):
        raise ValueError('存档在读取属性期间发生变化。')
    metadata = {key: probe[key] for key in ('save_date', 'build', 'known_build')}
    return rows, {**metadata, 'parser_version': version('fmsave')}


def visible_fallback(source, reason):
    return {'attributes': None, 'source': {**source, 'kind': 'visible_fallback', 'reason': reason},
            'evidence': reason + ' 本次沿用当前资料页可见读数。'}


def lookup_attributes(index, source, date_of_birth=None):
    rows, metadata = index
    source = {**source, **metadata}
    uid = source['player_id']
    if uid not in rows:
        return visible_fallback(source, '存档中未找到当前球员。')
    if rows[uid] is None:
        return visible_fallback(source, '存档有重复的球员 ID。')
    birthday, packed = rows[uid]
    if birthday and date_of_birth and birthday != date_of_birth:
        return visible_fallback(source, '存档人物生日与当前球员不符。')
    scores = {key: value for key, value in zip(_SCORE_KEYS, packed) if value}
    if not scores:
        return visible_fallback(source, '该球员没有可用的 1～20 属性。')
    verification = 'known_build=' + str(source['known_build']).lower()
    evidence = (f"存档 {source['save_date']}，球员 {uid} 的 1～20 属性"
                f"（fmsave {source['parser_version']}，FM {source['build']}，{verification}）。")
    return {'attributes': scores, 'source': {**source, 'kind': 'save_file'}, 'evidence': evidence}
