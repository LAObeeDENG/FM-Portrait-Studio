"""Compare confirmed worlds across local FM27 saves without changing the active registry."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2] / 'src'
sys.path.insert(0, str(ROOT))
from mymod.careers import probe_career, resolve_career, confirmed_witness


def legacy_witnesses(state):
    result = {}
    for p in state['players']:
        witness = confirmed_witness(p)
        if witness:
            result.setdefault(p['save_context'], {})[witness[0]] = witness[1]
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('saves', type=Path, nargs='+')
    cli.add_argument('--witness-state', type=Path, help='Read confirmed newgen IDs and game-read birthdays from this state.')
    args = cli.parse_args()
    legacy = legacy_witnesses(json.loads(args.witness_state.read_text('utf-8'))) if args.witness_state else {}
    records = {}
    for path in args.saves:
        result = probe_career(path, {uid for witnesses in legacy.values() for uid in witnesses},
                              known_snapshot_ids={s for r in records.values() for s in r['snapshot_ids']})
        decision = resolve_career(result, records.values(), legacy)
        if decision['record']:
            records[decision['career_id']] = decision['record']
        print(json.dumps({**result, 'status':decision['status'], 'career_id':decision['career_id'],
                          'legacy_contexts':decision['legacy_contexts']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
