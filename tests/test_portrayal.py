from copy import deepcopy
import json
from pathlib import Path
import unittest

from mymod.portrayal import derive_portrayal


class PortrayalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parents[1] / 'tools' / "examples" / "portrayal_cases.json"
        fixture = json.loads(path.read_text(encoding="utf-8"))
        cls.players = {case["id"]: {**fixture["player"], "football_profile": case["football_profile"]}
                       for case in fixture["cases"]}

    def test_crossed_body_and_attention_choices_change_only_their_own_segment(self):
        body_texts, attention_texts = {}, {}
        for body in ("turn", "step"):
            for attention in ("outlet", "ball"):
                result = derive_portrayal(self.players[body + "-" + attention], "match")
                self.assertEqual(result["role_context"], "midfielder")
                self.assertEqual(result["version"], "fragments-v3")
                self.assertEqual(result["selected"], "composed")
                self.assertIsNone(result["comparison_margin"])
                context, pose, gaze = result["segments"]
                self.assertEqual((context["slot"], pose["slot"], gaze["slot"]), ("context", "body", "attention"))
                self.assertEqual((pose["key"], gaze["key"]), (body, attention))
                self.assertEqual(result["text"], "".join(s["text"] for s in result["segments"]))
                self.assertEqual(body_texts.setdefault(body, pose["text"]), pose["text"])
                self.assertEqual(attention_texts.setdefault(attention, gaze["text"]), gaze["text"])
                self.assertEqual(len(pose["evidence"]), 3)
                self.assertEqual(len(gaze["evidence"]), 3)
                self.assertTrue({e["path"] for e in pose["evidence"]}.isdisjoint(e["path"] for e in gaze["evidence"]))
        self.assertEqual(len(set(body_texts.values())), 2)
        self.assertEqual(len(set(attention_texts.values())), 2)

    def test_same_passing_attributes_choose_role_specific_targets_and_one_instant(self):
        scenes = [(self.players["pass-" + role], role) for role in ("keeper", "defender", "forward")]
        attrs = scenes[0][0]["football_profile"]["attributes"]
        gaze_texts = set()
        for player, role in scenes:
            self.assertEqual(player["football_profile"]["attributes"], attrs)
            result = derive_portrayal(player, "match")
            frame, pose, gaze = result["segments"]
            self.assertEqual(result["role_context"], role)
            self.assertEqual(frame["key"], role)
            self.assertEqual([e["path"] for e in frame["evidence"]], ["football_profile.position"])
            self.assertIn("拍摄", frame["basis"])
            self.assertEqual(pose["key"], "set" if role == "keeper" else "turn")
            self.assertEqual(gaze["key"], "outlet")
            gaze_texts.add(gaze["text"])
            for gaze_word in ("目光", "视线", "注视", "看向", "眼睛"):
                self.assertNotIn(gaze_word, frame["text"] + pose["text"])
        self.assertEqual(len(gaze_texts), 3)

    def test_positions_are_resolved_as_sets_and_explicit_role_can_disambiguate(self):
        for position, expected in (("AMR / AMC", "midfielder"), ("AML / MR", "midfielder"), ("DM", "defender"),
                                   ("D (C) / WB (R)", "defender"), ("中卫", "defender"), ("SW", "defender"),
                                   ("后腰", "defender"), ("门将", "keeper"), ("ST (C)", "forward"), ("F", "forward"),
                                   ("defensive midfielder", "defender"), ("attacking midfielder", "midfielder"),
                                   ("unknown", "unknown"), ("DM / MC", "unknown"), ("MC / DM", "unknown")):
            result = derive_portrayal({"football_profile": {"position": position}}, "match")
            self.assertEqual(result["role_context"], expected, position)
        unresolved = derive_portrayal(self.players["mixed"], "match")
        self.assertEqual(unresolved["role_candidates"], ["forward", "keeper"])
        self.assertEqual(unresolved["role_context"], "unknown")
        self.assertEqual(unresolved["slots"]["body"]["reason"], "ambiguous_role")
        self.assertEqual([s["key"] for s in unresolved["segments"]], ["unknown", "outlet"])
        resolved = derive_portrayal(self.players["mixed-resolved"], "match")
        self.assertEqual((resolved["role_context"], resolved["slots"]["body"]["selected"]), ("keeper", "set"))
        self.assertEqual([e["path"] for e in resolved["segments"][0]["evidence"]],
                         ["football_profile.position", "football_profile.role"])
        for duties, expected in (("中锋", "forward"), ("中场", "unknown")):
            profile = {**self.players["mixed"]["football_profile"], "role": duties}
            self.assertEqual(derive_portrayal({"football_profile": profile}, "match")["role_context"], expected)

    def test_unknown_role_uses_only_generic_outfield_body_and_location(self):
        profile = {**self.players["pass-keeper"]["football_profile"], "position": None}
        result = derive_portrayal({"football_profile": profile}, "match")
        self.assertEqual(result["role_context"], "unknown")
        self.assertEqual(result["role_candidates"], [])
        self.assertEqual(set(result["slots"]["body"]["support_intervals"]), {"turn", "step"})
        self.assertEqual(result["segments"][0]["evidence"], [])

    def test_downgrading_all_twelve_values_keeps_selections_and_changes_visual_amplitude(self):
        high = self.players["turn-outlet"]
        low = deepcopy(high)
        attrs = low["football_profile"]["attributes"]
        for key in attrs:
            attrs[key] -= 7
        a = derive_portrayal(high, "match")
        b = derive_portrayal(low, "match")
        self.assertEqual([s["key"] for s in a["segments"]], [s["key"] for s in b["segments"]])
        self.assertEqual([s["comparison_margin"] for s in a["slots"].values()], [7, 7])
        self.assertEqual([s["comparison_margin"] for s in b["slots"].values()], [7, 7])
        self.assertEqual((a["intensity"], b["intensity"]), ("active", "restrained"))
        for original, shifted in zip(a["segments"][1:], b["segments"][1:], strict=True):
            self.assertNotEqual(original["text"], shifted["text"])
        known_low = derive_portrayal(self.players["low-turn-ball"], "match")
        self.assertEqual([s["key"] for s in known_low["segments"]], ["midfielder", "turn", "ball"])
        self.assertEqual(known_low["intensity"], "restrained")

    def test_uncertainty_and_missing_data_omit_only_the_affected_slot(self):
        for case, reason in (("uncertain-body", "overlap"), ("missing", "incomplete")):
            result = derive_portrayal(self.players[case], "match")
            self.assertEqual(result["slots"]["body"]["reason"], reason)
            self.assertEqual([s["slot"] for s in result["segments"]], ["context", "attention"])
        flat = derive_portrayal(self.players["flat"], "match")
        self.assertEqual((flat["selected"], flat["intensity"]), ("neutral", "neutral"))
        self.assertEqual([s["slot"] for s in flat["segments"]], ["context"])
        self.assertTrue(all(s["reason"] == "overlap" for s in flat["slots"].values()))

    def test_interval_comparison_uses_the_worst_endpoints_in_each_slot(self):
        for rival, reason, margin in (("4–6", "relative", 2), ("4–7", "close", 1),
                                      ("4–8", "overlap", 0), ("4–9", "overlap", -1)):
            attrs = dict.fromkeys(("vision", "passing", "first_touch"), "8–12")
            attrs.update(dict.fromkeys(("anticipation", "concentration", "decisions"), rival))
            choice = derive_portrayal({"football_profile": {"attributes": attrs}}, "match")["slots"]["attention"]
            self.assertEqual((choice["reason"], choice["comparison_margin"]), (reason, margin))
            self.assertEqual(choice["support_intervals"]["outlet"], [8, 12])
            self.assertEqual(next(e["value"] for e in choice["evidence"] if e["label"] == "决断"), rival)

    def test_single_complete_groups_require_all_three_and_adequate_lower_bound(self):
        for position, keys in (("ST", ("盘带", "灵活", "平衡")), ("GK", ("反应", "灵活", "爆发力"))):
            attrs = dict.fromkeys(keys, 12)
            for value, reason in (("—", "incomplete"), ("10–15", "insufficient_comparison"), (12, "supported")):
                attrs[keys[-1]] = value
                choice = derive_portrayal({"football_profile": {"position": position, "attributes": attrs}},
                                          "match")["slots"]["body"]
                self.assertEqual(choice["reason"], reason)
                self.assertIsNone(choice["comparison_margin"])

    def test_dortmund_match_observations_keep_the_role_and_distinguish_gaze(self):
        # Observed score intervals from the two FM27 match requests, 2026-12-01.
        simon = {"position": "后卫 (左, 中)", "attributes": {
            "盘带": "9-13", "灵活": "9-13", "平衡": "15-19", "爆发力": 12, "速度": "11-14", "无球跑动": "7-11",
            "视野": "13-16", "传球": 16, "停球": 14, "预判": "13-17", "集中": "12-15", "决断": "15-18"}}
        david = {"position": "后腰, 中场/前腰 (中)", "attributes": {
            "盘带": "13-19", "灵活": "13-19", "平衡": "9-14", "爆发力": "14-19", "速度": "11-16", "无球跑动": "9-15",
            "视野": "11-16", "传球": "14-19", "停球": "14-20", "决断": "7-14"}}
        a, b = (derive_portrayal({"football_profile": profile}, "match") for profile in (simon, david))
        self.assertEqual([s["key"] for s in a["segments"]], ["defender", "scan"])
        self.assertEqual([s["key"] for s in b["segments"]], ["unknown", "outlet"])
        self.assertEqual(a["slots"]["attention"]["reason"], "shared")
        self.assertEqual(len(a["segments"][1]["evidence"]), 6)
        self.assertEqual(b["segments"][1]["intensity"], "restrained")
        self.assertEqual(b["support_intervals"]["outlet"], [13, 18.33])
        self.assertIn("边线附近接应的队友", a["text"])
        self.assertIn("附近接应的队友", b["text"])

    def test_shared_high_body_when_tied_or_close_and_role_frame_without_attributes(self):
        for position, group, frame in (("门将", "keeper_ready", "球门前"), ("中后卫", "receive", "本方后场")):
            profile = {"position": position}
            bare = derive_portrayal({"football_profile": profile}, "match")
            self.assertEqual(bare["selected"], "neutral")
            self.assertIn(frame, bare["text"])
            attrs = dict.fromkeys(("盘带", "灵活", "平衡", "爆发力", "速度", "无球跑动", "反应", "防守站位", "强壮"), 13)
            profile["attributes"] = attrs
            for extra in (0, 1):
                attrs["灵活"] = 13 + extra
                body = derive_portrayal({"football_profile": profile}, "match")["slots"]["body"]
                self.assertEqual((body["selected"], body["reason"]), (group, "shared"))
                self.assertEqual(len(body["evidence"]), 6)

    def test_bad_or_duplicate_aliases_never_create_extra_evidence(self):
        player = {"football_profile": {"attributes": {"Vision": 15, "视野": 15, "passing": 14, "停球": 13}}}
        result = derive_portrayal(player, "match")
        self.assertEqual(result["slots"]["attention"]["selected"], "outlet")
        self.assertEqual(len(result["evidence"]), 3)
        player["football_profile"]["attributes"]["视野"] = "11–15"
        result = derive_portrayal(player, "match")
        self.assertEqual(result["slots"]["attention"]["reason"], "incomplete")
        self.assertNotIn("视野", [e["label"] for e in result["evidence"]])

    def test_age_appearance_and_country_do_not_decide_fragments_or_mutate_the_input(self):
        player = deepcopy(self.players["step-ball"])
        before = deepcopy(player)
        for style in ("studio", "match"):
            result = derive_portrayal(player, style)
            self.assertEqual(result, derive_portrayal({**player, "age": 34, "appearance": {}, "nationality": "荷兰"}, style))
        self.assertEqual(player, before)
        with self.assertRaises(ValueError):
            derive_portrayal(player, "other")


if __name__ == "__main__":
    unittest.main()
