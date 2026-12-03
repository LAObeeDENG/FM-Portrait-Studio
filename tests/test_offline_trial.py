from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from mymod.generation import build_prompt
from mymod.offline_trial import adapt_player
from scripts.verify_offline_portraits import check_output_samples, replay


class OfflineTrialTests(unittest.TestCase):
    def setUp(self):
        # Synthetic parser-shaped data; never represents the user's real save.
        self.record = {"unique_id": 102, "uid": 101, "name": "开发示例", "birth_date": "2010-12-31",
                       "age": 99, "height_cm": 180, "club_name": "示例所属俱乐部", "nation_id": 55,
                       "natural_positions": ["DL"], "raw_attributes": {"acceleration": 90},
                       "attributes": {"acceleration": 16, "dribbling": 15, "agility": 15, "balance": 14}}
        self.probe = {"sha256": "a" * 64, "strict": True, "unchanged_after_read": True,
                      "metadata": {"game": "FM27", "build": "27.1.1+test", "known_build": False,
                                   "date": "2027-03-31", "save_name": "开发存档"},
                      "parser_version": "test", "warnings": [{"type": "UnknownBuild", "message": "unverified"}],
                      "players": [self.record]}

    def test_uses_game_unique_id_and_keeps_unverified_reader_evidence(self):
        before = deepcopy(self.probe)
        player = adapt_player(self.record, self.probe)
        self.assertEqual(player["player_id"], "102")
        self.assertEqual(player["offline_source"]["internal_uid"], 101)
        self.assertFalse(player["offline_source"]["known_build"])
        self.assertEqual(player["offline_source"]["warnings"], self.probe["warnings"])
        self.assertIn("known_build=False", player["provenance"]["fields"]["player_id"]["evidence"])
        for missing in ("nationality", "portrait_target_id", "is_newgen"):
            self.assertNotIn(missing, player)
        self.assertEqual(self.probe, before)

    def test_age_uses_save_date_and_attributes_use_display_scale(self):
        player = adapt_player(self.record, self.probe)
        self.assertEqual(player["age"], 16)
        self.assertEqual(player["football_profile"]["attributes"]["acceleration"], 16)
        del self.record["attributes"]
        self.assertEqual(adapt_player(self.record, self.probe)["football_profile"]["attributes"], {})
        self.record["attributes"] = self.record["raw_attributes"]
        with self.assertRaises(ValueError):
            adapt_player(self.record, self.probe)

    def test_compact_defender_positions_preserve_defender_context(self):
        self.record["attributes"] = {"marking": 15, "positioning": 15, "anticipation": 16}
        for position in ("DL", "DR", "WBL", "WBR", "SW", "DC", "DM"):
            self.record["natural_positions"] = [position]
            player = adapt_player(self.record, self.probe)
            self.assertEqual(build_prompt(player, "match")["portrayal"]["role_context"], "defender")

    def test_missing_ui_identity_or_unstable_save_cannot_be_used(self):
        for value in (None, 0, True, "102"):
            with self.assertRaises(ValueError):
                adapt_player({**self.record, "unique_id": value}, self.probe)
        for change in ({"unchanged_after_read": False}, {"strict": False}, {"sha256": "bad"}, {"error": "failed"}):
            with self.assertRaises(ValueError):
                adapt_player(self.record, {**self.probe, **change})

    def test_replay_uses_existing_builder_and_clean_text_without_mutation(self):
        before = deepcopy(self.probe)
        sample = replay(self.probe)[0]
        for style in ("studio", "match"):
            prompt = sample["prompts"][style]
            self.assertEqual(prompt, build_prompt(sample["player"], style, identity_mode="redesign"))
            if style == 'match':
                self.assertEqual(prompt["portrayal"]["slots"]["body"]["selected"], "turn")
            else:
                self.assertEqual(prompt['portrayal']['reason'], 'studio_fixed')
                self.assertIn('近正面自然站立，双肩放松，平视镜头', prompt['text'])
            self.assertNotIn("fmsave", prompt["text"])
            self.assertNotIn("爆发力", prompt["text"])
            self.assertNotIn("game_read", prompt["text"])
        self.assertEqual(self.probe, before)
        self.probe["players"].append(deepcopy(self.record))
        with self.assertRaises(ValueError):
            replay(self.probe)

    def test_missing_names_are_not_replaced_with_mislabelled_identifiers(self):
        with self.assertRaises(ValueError):
            adapt_player({**self.record, "name": None}, self.probe)
        self.probe["metadata"]["save_name"] = ""
        with self.assertRaises(ValueError):
            adapt_player(self.record, self.probe)

    def test_smaller_trial_cannot_leave_old_player_files_in_current_report(self):
        samples = replay(self.probe)
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            check_output_samples(output, samples)
            (output / "trial.json").write_text(json.dumps({"samples": samples}), encoding="utf-8")
            check_output_samples(output, samples)
            with self.assertRaises(ValueError):
                check_output_samples(output, [])
            changed = deepcopy(samples)
            changed[0]["prompts"]["match"]["portrayal"]["version"] = "future-version"
            with self.assertRaisesRegex(ValueError, "转换版本"):
                check_output_samples(output, changed)
            self.assertEqual(json.loads((output / "trial.json").read_text(encoding="utf-8"))["samples"], samples)


if __name__ == "__main__":
    unittest.main()
