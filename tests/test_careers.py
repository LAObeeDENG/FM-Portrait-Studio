import unittest

from mymod.careers import resolve_career


class CareerTests(unittest.TestCase):
    witnesses = {'11':'2010-01-02', '12':'2010-04-02', '13':'2011-08-09', '14':'2009-10-12'}

    def decide(self, snapshot, visible, records=(), legacy=None):
        return resolve_career({'game_version':'FM27', 'snapshot_id':snapshot, 'witnesses':visible}, records, legacy)

    def test_progress_uses_confirmed_people_and_snapshot_can_be_reopened_without_roster(self):
        legacy = {'old context': self.witnesses}
        first = self.decide('march', dict(list(self.witnesses.items())[:3]), legacy=legacy)
        later = self.decide('april', self.witnesses, [first['record']], legacy)
        self.assertEqual(later['career_id'], first['career_id'])
        self.assertEqual(later['record']['witnesses'], self.witnesses)
        self.assertEqual(later['record']['snapshot_ids'], ['march', 'april'])
        self.assertEqual(first['record']['snapshot_ids'], ['march'])
        repeat = self.decide('april', {}, [later['record']], legacy)
        self.assertEqual((repeat['status'], repeat['legacy_contexts']), ('known_snapshot', ['old context']))

    def test_scarce_or_unconfirmed_people_do_not_join_worlds(self):
        first = self.decide('one', self.witnesses, legacy={'old context':self.witnesses})
        second = self.decide('two', {'11':'2010-01-02'}, [first['record']])
        self.assertNotEqual(second['career_id'], first['career_id'])
        self.assertEqual(second['record']['witnesses'], {})
        self.assertEqual(self.decide('three',self.witnesses,[second['record']])['status'], 'new_snapshot')

    def test_mixed_birthdays_and_duplicate_world_matches_remain_unresolved(self):
        r = self.decide('one', self.witnesses, legacy={'old context':self.witnesses})['record']
        conflict = self.decide('two', {**self.witnesses, '14':'2012-01-01'}, [r])
        self.assertEqual((conflict['status'], conflict['career_id']), ('ambiguous', None))
        self.assertEqual(self.decide('three',self.witnesses,[r,{**r,'id':'other'}])['status'], 'ambiguous')
