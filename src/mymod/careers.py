"""Identify saved FM careers from a loaded file and independently confirmed newgen witnesses."""
from contextlib import contextmanager
import gc
from hashlib import sha256
from pathlib import Path
from threading import Lock
from uuid import uuid4
import os
import struct
import sys
import warnings

from . import PROJECT_ROOT
from .profile_data import matches_newgen_resource


_SECTIONS = ('game_info', 'save_game_summary', 'weather_manager', 'regeneration_manager')
# Full FM player tables are large. Loads, rotation scans and background reads share this slot.
_roster_lock = Lock()


@contextmanager
def roster_read():
    with _roster_lock:
        try:
            yield
        finally:
            # Release parser cycles and Python's free lists before another full scan.
            gc.collect()


def confirmed_witness(player):
    uid = str(player['player_id']).removeprefix('r-')
    birthday = player.get('date_of_birth')
    source = (player.get('provenance') or {}).get('fields', {}).get('date_of_birth', {}).get('source')
    if (player.get('source') != 'synthetic' and birthday and source == 'game_read'
            and player.get('is_newgen') is True and player.get('portrait_target_id') == 'r-' + uid
            and matches_newgen_resource(uid, player.get('portrait_evidence'))):
        return uid, birthday
    return None


def _load_reader():
    reader_dir = str(PROJECT_ROOT / 'local/tools/offline-reader')
    if reader_dir not in sys.path:
        sys.path.insert(0, reader_dir)


def matches_loaded_world(path):
    """Check FM's extracted history, never assign a career from these members."""
    _load_reader()
    from fmsave._container import read_index, read_section

    temp = Path(os.environ['LOCALAPPDATA']) / 'Sports Interactive' / 'Football Manager 27' / 'Temporary'
    index = read_index(path)
    for name in ('player_stats_hist_dt', 'injury_histories_dt', 'person_record_history_dt'):
        member = index.sections.get(name)
        file = temp / (name + '.cmt')
        if (not member or member.extension != '.cmt' or not file.is_file()
                or not 0 < member.decompressed_size == file.stat().st_size <= 32 * 1024 * 1024
                or read_section(index, name) != file.read_bytes()):
            return False
    return True


def probe_career(path, witness_ids=(), *, known_snapshot_ids=(), on_players=None):
    """Read a snapshot; only request the expensive player table when witnesses are needed."""
    _load_reader()
    import fmsave
    from fmsave._container import read_index, read_section
    from fmsave._version import read_save_info

    source = Path(path).resolve()
    index = read_index(source)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', fmsave.UnknownBuildWarning)
        info = read_save_info(index)
    if info.game != 'FM27':
        raise ValueError('尚未验证此版本的存档识别。')
    digest = sha256(b'fm27-snapshot-members-v1\0')
    for entry in index.entries:
        digest.update((entry.name + entry.extension + '\0').encode('ascii'))
        digest.update(struct.pack('<QQ', entry.compressed_size, entry.decompressed_size))
    for section in _SECTIONS:
        member = read_section(index, section)
        digest.update(struct.pack('<Q', len(member)))
        digest.update(member)
    wanted = {str(uid) for uid in witness_ids}
    witnesses = {}
    snapshot = digest.hexdigest()
    if wanted and snapshot not in known_snapshot_ids:
        with roster_read(), fmsave.Save(index, info, strict=True) as save:
            players = save.players()
            for player in players:
                uid = str(player.unique_id)
                if uid in wanted:
                    # Duplicate IDs cannot distinguish the requested player.
                    witnesses[uid] = player.birth_date.isoformat() if uid not in witnesses and player.birth_date else None
            if on_players is not None:
                on_players(players)
            del players
    return {'save_path': str(source), 'game_version': info.game, 'build': info.build, 'parser_version': fmsave.__version__,
            'known_build': info.known_build, 'save_date': info.game_date.isoformat() if info.game_date else None,
            'snapshot_id': snapshot, 'witnesses': {k:v for k,v in witnesses.items() if v},
            'identity_evidence': {'scheme': 'fm27-snapshot-members-v1', 'members': list(_SECTIONS),
                                  'directory_entries': len(index.entries)}}


def resolve_career(probe, records, legacy_witnesses=None):
    """Return a new registry record; the caller persists it after validating the load event.

    Registered witnesses come from a game-confirmed newgen resource plus a birth date.
    An ID found in an unrelated save's player table does not confer that status.
    """
    visible = probe['witnesses']
    legacy_witnesses = legacy_witnesses or {}
    snapshot = probe['snapshot_id']
    relevant = [r for r in records if r['game_version'] == probe['game_version']]
    ambiguous = {'status': 'ambiguous', 'career_id': None, 'record': None, 'legacy_contexts': []}

    def enough(expected):
        return len({dob for uid, dob in expected.items() if visible.get(uid) == dob}) >= 3

    def conflicts(expected):
        return any(expected[uid] != visible[uid] for uid in expected.keys() & visible.keys())

    aliases = [label for label, expected in legacy_witnesses.items() if enough(expected)]
    sources = [r for r in relevant if snapshot in r['snapshot_ids'] or enough(r['witnesses'])
               or set(aliases).intersection(r['legacy_contexts'])]
    if len(sources) > 1 or len(aliases) > 1 or any(conflicts(legacy_witnesses[label]) for label in aliases):
        return ambiguous
    if sources:
        prior = sources[0]
        if conflicts(prior['witnesses']):
            return ambiguous
        status = 'known_snapshot' if snapshot in prior['snapshot_ids'] else 'matched_witnesses'
    else:
        prior = {'id':'career-' + uuid4().hex, 'game_version':probe['game_version'],
                 'snapshot_ids':[], 'witnesses':{}, 'legacy_contexts':[]}
        status = 'matched_witnesses' if aliases else 'new_snapshot'
    confirmed = dict(prior['witnesses'])
    for label in aliases:
        confirmed.update({uid: dob for uid, dob in legacy_witnesses[label].items() if visible.get(uid) == dob})
    record = {**prior, 'witnesses':confirmed, 'snapshot_ids':list(dict.fromkeys([*prior['snapshot_ids'], snapshot])),
              'legacy_contexts':sorted(set(prior['legacy_contexts']) | set(aliases))}
    return {'status':status, 'career_id':record['id'], 'record':record, 'legacy_contexts':record['legacy_contexts']}
