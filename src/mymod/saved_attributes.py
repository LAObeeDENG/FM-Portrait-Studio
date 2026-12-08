"""Public FM attributes from one confirmed, read-only save snapshot."""

from array import array
from bisect import bisect_left
from datetime import date
from pathlib import Path
from struct import Struct
import json
import sys
import warnings

from .careers import probe_career, roster_read
from .profile_data import ATTRIBUTE_LABELS

# The format exists only in memory. Zero marks a missing or invalid FM score.
_SCORE_KEYS = tuple(ATTRIBUTE_LABELS)
_ROW = Struct(f'<IHI{len(_SCORE_KEYS)}s')  # birthday ordinal, height, position offset, scores


def file_fingerprint(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def can_preload():
    # Leave headroom for FM and the parser's temporary player table on Windows.
    if sys.platform != 'win32':
        return True
    import ctypes
    status = (ctypes.c_ulonglong * 8)()
    status[0] = ctypes.sizeof(status)  # MEMORYSTATUSEX starts with two DWORDs
    return bool(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) and status[2] >= 2 * 1024**3)


def index_players(players):
    # Keep no objects from the decoded table alive, including position tuples and IDs.
    ids, rows = array('q'), bytearray()
    positions, offsets = bytearray(), {}
    # Only loaned players need club data. Keep the text detached from the decoded roster.
    loans, starts, payload = array('I'), array('I', [0]), bytearray()
    for player in sorted((p for p in players if p.unique_id), key=lambda p: int(p.unique_id)):
        ids.append(int(player.unique_id))
        scores = bytearray()
        for key in _SCORE_KEYS:
            value = getattr(player.attributes, key, None)
            scores.append(value if type(value) is int and 1 <= value <= 20 else 0)
        birthday = player.birth_date.toordinal() if player.birth_date else 0
        position = ' / '.join(getattr(player, 'natural_positions', ()) or ())
        if position not in offsets:
            offsets[position] = len(positions)
            positions.extend(position.encode() + b'\0')
        rows.extend(_ROW.pack(birthday, getattr(player, 'height_cm', None) or 0, offsets[position], bytes(scores)))
        contract = getattr(player, 'contract', None)
        if (contract and contract.on_loan and player.club_uid and contract.loan_parent_club_uid
                and player.club_uid != contract.loan_parent_club_uid and contract.loan_parent_club_name
                and (player.club_short_name or player.club_name) and contract.loan_start and contract.loan_end):
            loan = dict(club=player.club_short_name or player.club_name, full=player.club_name,
                        parent=contract.loan_parent_club_name, start=contract.loan_start.isoformat(),
                        end=contract.loan_end.isoformat())
            loans.append(len(ids) - 1)
            payload.extend(json.dumps(loan, ensure_ascii=False, separators=(',', ':')).encode())
            starts.append(len(payload))
    return ids, rows, positions, loans, starts, payload


def attribute_index(rows, probe):
    return rows, {key: probe[key] for key in ('save_date', 'build', 'known_build', 'parser_version')}


def read_attribute_index(save_path, snapshot_id):
    path = Path(save_path)
    before = file_fingerprint(path)
    # The career probe locates the bundled reader and checks the identifying members.
    probe = probe_career(path)
    if probe['snapshot_id'] != snapshot_id:
        raise ValueError('文件与已确认的生涯快照不符。')
    import fmsave

    with roster_read(), warnings.catch_warnings():
        warnings.simplefilter('ignore', fmsave.UnknownBuildWarning)
        with fmsave.open(path, strict=True) as save:
            rows = index_players(save.players())
    if before != file_fingerprint(path):
        raise ValueError('存档在读取属性期间发生变化。')
    return attribute_index(rows, probe)


def visible_fallback(source, reason):
    return {'attributes': None, 'source': {**source, 'kind': 'visible_fallback', 'reason': reason},
            'evidence': reason + ' 本次沿用当前资料页可见读数。'}


def lookup_attributes(index, source, date_of_birth=None):
    (ids, rows, positions, loans, starts, payload), metadata = index
    source = {**source, **metadata}
    uid = source['player_id']
    number = int(uid) if uid.isdecimal() else -1
    i = bisect_left(ids, number)
    if i == len(ids) or str(ids[i]) != uid:
        return visible_fallback(source, '存档中未找到当前球员。')
    if i + 1 < len(ids) and ids[i + 1] == number:
        return visible_fallback(source, '存档有重复的球员 ID。')
    ordinal, height, offset, packed = _ROW.unpack_from(rows, i * _ROW.size)
    birthday = date.fromordinal(ordinal).isoformat() if ordinal else None
    if birthday and date_of_birth and birthday != date_of_birth:
        return visible_fallback(source, '存档人物生日与当前球员不符。')
    scores = {key: value for key, value in zip(_SCORE_KEYS, packed) if value}
    profile = {'date_of_birth': birthday, 'save_date': source.get('save_date')}
    n = bisect_left(loans, i)
    if n < len(loans) and loans[n] == i:
        profile['loan'] = json.loads(payload[starts[n]:starts[n + 1]])
    if height and 0 < height <= 260:
        profile['height_cm'] = height
    if positions[offset]:
        profile['position'] = positions[offset:positions.index(0, offset)].decode()
    if not scores:
        return {**visible_fallback(source, '该球员没有可用的 1～20 属性。'), 'profile': profile}
    verification = 'known_build=' + str(source['known_build']).lower()
    evidence = (f"存档 {source['save_date']}，球员 {uid} 的 1～20 属性"
                f"（fmsave {source['parser_version']}，FM {source['build']}，{verification}）。")
    return {'attributes': scores, 'profile': profile, 'source': {**source, 'kind': 'save_file'}, 'evidence': evidence}
