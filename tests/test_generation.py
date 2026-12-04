import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mymod.generation import ManualProvider, build_prompt, import_image, profile_fields, resolve_identity_mode
from mymod.store import Store
from PIL import Image


ROOT = Path(__file__).resolve().parents[1] / 'tools'


def encode(image, image_format, **options):
    with io.BytesIO() as stream:
        image.save(stream, format=image_format, **options)
        return stream.getvalue()


class PromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.players = json.loads((ROOT / "examples/player_examples.json").read_text(encoding="utf-8"))["players"]

    def test_two_styles_use_same_facts_but_different_composition(self):
        player = self.players[0]
        studio = build_prompt(player, "studio")
        match = build_prompt(player, "match")
        self.assertEqual(studio["facts"], match["facts"])
        self.assertEqual(studio["facts"]["肤色"], "浅橄榄色")
        self.assertEqual(studio["facts"]["资料来源"], "虚构示例")
        self.assertIn("真实人像摄影质感，保留自然的皮肤纹理、细微毛孔、肤色变化和发丝细节。", studio["photography"])
        self.assertIn("真实赛场摄影风格，保留自然的皮肤纹理。", match["photography"])
        for phrase in ("保留下颌", "突出面部", "细微毛孔", "肤色变化", "发丝细节"):
            self.assertNotIn(phrase, match["text"])
        for brief in (studio, match):
            self.assertNotIn("水印", brief["text"])
            self.assertIn("国籍仅作背景，不据此指定族裔。", brief["identity_direction"])
            self.assertIn("肩颈和上身比例符合球员的身高、体重及体型。", brief["identity_direction"])
        self.assertIn("定妆照", studio["text"])
        self.assertIn("赛场近景", match["text"])
        self.assertIn("使用柔和均匀光线与中性浅灰背景。", studio["text"])
        self.assertNotIn("透明背景", studio["text"])
        self.assertEqual(studio["output_background"], "opaque")
        self.assertNotIn("透明背景", match["text"])
        self.assertIn("虚化草地或看台", match["text"])
        self.assertIn("上胸", studio["text"])
        self.assertNotIn("胸腹", studio["text"])
        self.assertNotEqual(studio['portrayal']['text'], match['portrayal']['text'])
        self.assertNotIn(studio['portrayal']['text'], str(studio['facts']))
        self.assertEqual(studio["warnings"], [])

    def test_studio_pose_is_fixed_for_every_identity_option_and_attribute_profile(self):
        pose = "近正面自然站立，双肩放松，平视镜头。"
        keys = ("盘带", "灵活", "平衡", "爆发力", "速度", "无球跑动", "视野", "传球", "停球", "预判", "集中", "决断")
        profiles = (("后卫", dict.fromkeys(keys, 16)), ("前腰", dict.fromkeys(keys, 6)), ("门将", {}))
        for position, attributes in profiles:
            player = {"football_profile": {"position": position, "attributes": attributes}}
            for mode, original in (("redesign", False), ("preserve", False), ("redesign", True)):
                with self.subTest(position=position, mode=mode, original=original):
                    brief = build_prompt(player, "studio", identity_mode=mode, use_original_portrait=original)
                    section = brief["text"].split("\n\n人物表现\n")[1].split("\n\n摄影要求\n")[0]
                    self.assertEqual(section, pose)
                    self.assertEqual(brief["portrayal"]["selected"], "studio_fixed")
                    self.assertEqual(brief["portrayal"]["evidence"], [])
                    self.assertEqual(brief["portrayal"]["slots"], {})
                    self.assertNotIn("镜头边缘", brief["text"])

    def test_unknowns_and_accepted_reference(self):
        player = {"source": "user_provided", "nationality": "巴西", "appearance": None}
        brief = build_prompt(player, "match", True)
        self.assertNotIn("肤色", brief["facts"])
        self.assertNotIn("深棕", brief["text"])
        self.assertIn("肤色", str(brief["warnings"]))
        self.assertIn("已采用", brief["text"])
        self.assertIn("沿用未发生变化的外貌特征", brief["text"])
        self.assertNotIn("创作空间", str(brief["warnings"]))
        self.assertNotIn("已采用", build_prompt(player, "match")["text"])
        self.assertIn("创作空间", str(build_prompt(player, "match")["warnings"]))

    def test_team_kit_snapshot_replaces_previous_clothing_for_both_styles(self):
        player = {**self.players[0], "kit_reference": {"primary_colour": "旧款紫色"}}
        kit = {"id": "test-kit", "game_version": "FM27", "save_context": "测试用", "club": "测试队",
               "label": "开发款", "description": "绿色圆领，双肩有白条。", "source": "开发对照资料",
               "image_path": "team_kits/test-kit.png"}
        for style in ("studio", "match"):
            original = build_prompt(player, style)
            self.assertIn("旧款紫色", original["text"])
            for mode in ("redesign", "preserve"):
                brief = build_prompt(player, style, identity_mode=mode, kit_reference=kit)
                self.assertEqual(brief["kit_reference"], kit)
                self.assertIsNot(brief["kit_reference"], kit)
                self.assertEqual(brief["portrayal"], original["portrayal"])
                self.assertIn("kit.png", brief["text"])
                self.assertIn("忽略图中人物的脸", brief["text"])
                self.assertIn(kit["description"], brief["text"])
                self.assertNotIn("旧款紫色", brief["text"])
                self.assertNotIn(kit["source"], brief["text"])
                if mode == "preserve":
                    self.assertIn("穿着本次指定的球衣", brief["text"])
            simple = build_prompt(player, style, kit_reference={**kit, "image_path": None})
            self.assertIn(kit["description"], simple["text"])
            self.assertNotIn("kit.png", simple["text"])
            plain = build_prompt(player, style, kit_reference={**kit, "image_path": None, "description": ""})
            self.assertIn("素色", plain["text"])
            self.assertNotIn("旧款紫色", plain["text"])

    def test_only_automatic_appearance_reaches_both_styles_while_provenance_stays_local(self):
        # In-memory fixture with three different provenance types.
        values = {"eye_colour": ("眼色", "琥珀色", "game_read", "游戏自动读取"),
                  "facial_hair": ("胡须", "短胡茬", "game_screen", "游戏画面核对"),
                  "facial_hair_colour": ("胡须颜色", "深棕色", "user_provided", "人工补充"),
                  "skin_details": ("皮肤细节", "雀斑", "game_read", "游戏自动读取")}
        player = {"source": "game_read", "appearance": {k: v[1] for k, v in values.items()},
                  "provenance": {"fields": {"appearance." + k: {"source": v[2], "evidence": "local-enum-proof-" + k}
                                            for k, v in values.items()}}}
        rows = {r["path"]: r for r in profile_fields(player)}
        for style in ("studio", "match"):
            for mode in ("redesign", "preserve"):
                with self.subTest(style=style, mode=mode):
                    brief = build_prompt(player, style, identity_mode=mode)
                    facts_text = brief["text"].split("\n\n人物表现", 1)[0]
                    for key, (label, description, source, source_label) in values.items():
                        if source == "game_read":
                            self.assertEqual(brief["facts"][label], description)
                            self.assertEqual(brief["fact_sources"][label], source_label)
                            self.assertIn(f"{label}：{description}", facts_text)
                        else:
                            self.assertNotIn(label, brief["facts"])
                            self.assertNotIn(label, brief["fact_sources"])
                            self.assertNotIn(f"{label}：{description}", facts_text)
                        self.assertEqual(rows["appearance." + key]["source"], source)
                        self.assertEqual(rows["appearance." + key]["evidence"], "local-enum-proof-" + key)
                        self.assertNotIn(source_label, brief["text"])
                    self.assertNotIn("local-enum-proof", brief["text"])
                    for invented in ("眼型", "鼻型", "脸型"):
                        self.assertNotIn(invented, facts_text)

    def test_missing_appearance_details_match_legacy_input_and_confirmed_absence_is_visible(self):
        legacy = self.players[0]
        placeholders = {"eye_colour": " Unknown ", "facial_hair": "-", "facial_hair_style": None,
                        "facial_hair_colour": None, "skin_details": ""}
        for style in ("studio", "match"):
            old = build_prompt(legacy, style)
            for invalid in (placeholders, dict.fromkeys(placeholders, 3), dict.fromkeys(placeholders, "255")):
                player = {**legacy, "appearance": {**legacy["appearance"], **invalid}}
                self.assertEqual(build_prompt(player, style), old)
            for label in ("眼色", "胡须", "胡须颜色", "皮肤细节"):
                self.assertNotIn(label, old["text"])
            present = build_prompt({"appearance": {"facial_hair": "无胡须"}}, style)
            self.assertIn("胡须：无胡须", present["text"])
            self.assertNotIn("胡须颜色", present["facts"])

    def test_updated_appearance_uses_accepted_reference_and_preserves_earlier_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            state = store.add_player({"name": "测试球员", "save_context": "测试存档", "game_version": "FM27", "player_id": "123"})
            key = state["selected_key"]
            with patch("mymod.generation.PROMPT_VERSION", "portrait-v5"):
                old_request = store.prompt(key, "studio", identity_mode="redesign")
            with Image.new("RGB", (8, 8), "grey") as card:
                candidate = store.import_candidate(old_request["id"], "unit-test.png", encode(card, "PNG"))["candidates"][-1]
            with self.assertRaisesRegex(ValueError, "已采用头像"):
                store.prompt(key, "match", identity_mode="preserve")
            store.accept(key, candidate["id"])
            store.update_player(key, {"appearance": {"eye_colour": "灰色"}})
            updated = store.prompt(key, "match", identity_mode="preserve")
            self.assertEqual(updated["reference_id"], candidate["id"])
            self.assertEqual(updated["prompt_version"], "portrait-v22")
            self.assertIn("同一名球员", updated["text"])
            self.assertIn("眼色：灰色", updated["text"])
            self.assertIsNone(store.prompt(key, "studio", identity_mode="redesign")["reference_id"])
            previous = Store(directory).state()["requests"][0]
            self.assertEqual(previous, old_request)
            self.assertEqual(previous["prompt_version"], "portrait-v5")
            self.assertNotIn("眼色", previous["facts"])

    def test_native_refresh_of_hair_length_or_beard_hides_only_its_colour_in_model_text(self):
        identity = {"game_version": "FM27", "save_context": "测试存档",
                    "name": "毛发刷新夹具", "player_id": "12001"}
        colours = {"hair_colour": "深棕色", "facial_hair_colour": "浅棕色"}
        with tempfile.TemporaryDirectory() as directory:
            store = Store(directory)
            player = store.bind_game_player({**identity, "profile": {
                "appearance": {**colours, "hair_length": "短发", "hair_style": "短发侧梳", "facial_hair": "短胡茬"}}})
            key = player["key"]
            first = store.prompt(key, "studio")
            self.assertIn("发色：深棕色", first["text"])
            self.assertIn("胡须颜色：浅棕色", first["text"])
            for update, head_visible, beard_visible in (({"facial_hair": "无胡须"}, True, False),
                                                       ({"hair_length": "光头"}, False, False),
                                                       ({"facial_hair": "短胡茬"}, False, True)):
                store.bind_game_player({**identity, "profile": {"appearance": update}})
                for style in ("studio", "match"):
                    with self.subTest(update=update, style=style):
                        request = store.prompt(key, style)
                        self.assertEqual("发色：深棕色" in request["text"], head_visible)
                        self.assertEqual("发型：短发侧梳" in request["text"], head_visible)
                        self.assertEqual(request['player_snapshot']['appearance']['hair_style'], '短发侧梳')
                        self.assertEqual("胡须颜色：浅棕色" in request["text"], beard_visible)
                        for field, label in (("hair_colour", "发色"), ("facial_hair_colour", "胡须颜色")):
                            self.assertEqual(request["facts"][label], colours[field])
                            self.assertEqual(request["player_snapshot"]["appearance"][field], colours[field])
                            self.assertEqual(request["fact_sources"][label], "游戏自动读取")
                        for value in update.values():
                            self.assertIn(value, request["text"])
            self.assertEqual(Store(directory).state()["requests"][0], first)

    def test_explicit_english_absence_and_missing_observations_have_different_meanings(self):
        colours = {"hair_colour": "棕色", "facial_hair_colour": "灰色"}
        for mode in ("preserve", "redesign"):
            absent = build_prompt({"appearance": {**colours, "hair_length": " Bald ", "facial_hair": "None",
                                                   "facial_hair_style": "旧的补录造型"}},
                                  "studio", identity_mode=mode)
            self.assertNotIn("发色：棕色", absent["text"])
            self.assertNotIn("胡须颜色：灰色", absent["text"])
            self.assertNotIn("旧的补录造型", absent["text"])
            self.assertEqual(absent['facts']['胡须造型'], "旧的补录造型")
            unknown = build_prompt({"appearance": {**colours, "hair_length": None, "facial_hair": None}},
                                   "studio", identity_mode=mode)
            self.assertIn("发色：棕色", unknown["text"])
            self.assertIn("胡须颜色：灰色", unknown["text"])
            empty = build_prompt({"appearance": {}}, "studio", identity_mode=mode)
            self.assertNotIn("光头", empty["text"])
            self.assertNotIn("无胡须", empty["text"])

    def test_identity_mode_is_independent_of_style_and_legacy_flag(self):
        for style in ("studio", "match"):
            with self.subTest(style=style):
                redesign = build_prompt(self.players[1], style, identity_mode="redesign")
                preserve = build_prompt(self.players[1], style, identity_mode="preserve")
                self.assertEqual(redesign, build_prompt(self.players[1], style, False))
                self.assertEqual(preserve, build_prompt(self.players[1], style, True))
                self.assertEqual(redesign["facts"], preserve["facts"])
                self.assertEqual(redesign["identity_mode"], "redesign")
                self.assertEqual(preserve["identity_mode"], "preserve")
                self.assertIn("具有个人辨识度的真人面孔", redesign["text"])
                self.assertIn("同一名球员", preserve["text"])
                rendered = build_prompt(self.players[1], style, use_original_portrait=True)
                self.assertIn("game-portrait.png", rendered["text"])
                self.assertIn("脸部轮廓、五官布局、发型和胡须特征", rendered["text"])
                self.assertIn("具体外貌以人物资料为准", rendered["text"])
                self.assertNotIn("已采用的人像", rendered["text"])
                self.assertEqual(rendered["portrayal"], redesign["portrayal"])
        for flag, mode in ((True, "redesign"), (False, "preserve"), ("false", None), (None, "keep")):
            with self.subTest(flag=flag, mode=mode), self.assertRaises(ValueError):
                resolve_identity_mode(flag, mode)

    def test_save_age_uses_game_date_on_both_sides_of_birthday(self):
        player = {"date_of_birth": "2009-08-20", "save_date": "2026-08-19", "age": 21}
        brief = build_prompt(player, "studio")
        self.assertEqual(brief["facts"]["存档年龄（岁）"], 16)
        self.assertIn("符合16岁的年龄特征", brief["text"])
        self.assertNotIn("岁", build_prompt({}, "studio")["text"])
        self.assertIn("日期不符", str(brief["warnings"]))
        player["save_date"] = "2026-08-20"
        self.assertIn("符合17岁的年龄特征", build_prompt(player, "studio", use_original_portrait=True)["text"])
        self.assertIn("当前年龄（17岁）", build_prompt(player, "match", True)["text"])

    def test_single_score_cannot_choose_expression_and_raw_range_stays_local(self):
        player = {"source": "game_read", "football_profile": {"position": "后腰", "attributes": {"composure": "14–17"}},
                  "provenance": {"fields": {"football_profile.attributes.composure": {"source": "game_screen"}}}}
        mixed = build_prompt(player, "match")
        self.assertEqual(mixed["facts"]["足球属性 · 镇定"], "14–17")
        self.assertNotIn("14–17", mixed["text"])
        self.assertEqual(mixed['fact_sources']['足球属性 · 镇定'], '游戏画面核对')
        self.assertEqual(mixed['portrayal']['selected'], 'neutral')
        self.assertNotIn("参考镇定属性", str(mixed["creative_direction"]))
        player["football_profile"]["attributes"]["composure"] = "16–18"
        steady = build_prompt(player, "match")
        self.assertEqual(steady['portrayal']['selected'], 'neutral')
        self.assertEqual(steady["facts"]["足球属性 · 镇定"], "16–18")

    def test_model_text_excludes_provenance_scores_and_identity_metadata(self):
        player = {**self.players[0], 'name': '开发资料姓名', 'save_context': 'private-career-path',
                  'save_date': '2030-03-01', 'date_of_birth': '2012-01-02', 'player_id': '9910001',
                  'football_profile': {'position': '右前腰', 'role': '进攻型组织核心', 'traits': ['喜欢短传'],
                    'attributes': {'acceleration': 17, 'dribbling': 16, 'balance': 15, 'vision': 14, 'passing': 14, 'first_touch': 13}}}
        original = json.dumps(player, ensure_ascii=False, sort_keys=True)
        brief = build_prompt(player, 'match')
        self.assertEqual(brief['portrayal']['selected'], 'composed')
        self.assertEqual(brief['portrayal']['slots']['attention']['selected'], 'outlet')
        self.assertIn(brief['portrayal']['text'], brief['text'])
        self.assertIn('年龄（岁）：18', brief['text'])
        for metadata in ('private-career-path', '9910001', '2012-01-02', '2030-03-01', '〔', '虚构示例', '足球属性', '爆发力', '停球', 'portrayal'):
            self.assertNotIn(metadata, brief['text'])
        self.assertEqual(brief['facts']['足球属性 · 爆发力'], 17)
        self.assertEqual(brief['facts']['球员习惯'], '喜欢短传')
        self.assertTrue(brief['portrayal']['evidence'])
        self.assertEqual(json.dumps(player, ensure_ascii=False, sort_keys=True), original)

    def test_invalid_style_and_manual_provider(self):
        with self.assertRaises(ValueError):
            build_prompt({}, "other")
        brief = build_prompt(self.players[0], "studio")
        with self.assertRaisesRegex(ValueError, "尚未配置生图 API"):
            ManualProvider().generate(brief)
        self.assertEqual(ManualProvider(b"manually generated").generate(brief), b"manually generated")


class ImageImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "portrait.png"

    def test_rgba_png_is_cropped_and_preserves_transparency(self):
        with Image.new("RGBA", (120, 60)) as img:
            img.paste((205, 30, 31, 255), (48, 18, 73, 43))
            img.paste((205, 30, 31, 128), (36, 6, 45, 15))
            content = encode(img, "PNG")
        meta = import_image(content, self.path)
        self.assertEqual(meta["crop_box"], [30, 0, 90, 60])
        self.assertEqual(meta["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        with Image.open(self.path) as result:
            self.assertEqual(result.size, (512, 512))
            self.assertEqual(result.mode, "RGBA")
            self.assertEqual(result.getpixel((0, 0))[3], 0)
            self.assertEqual(result.getpixel((85, 85))[3], 128)
            self.assertEqual(result.getpixel((256, 256))[3], 255)

    def test_jpeg_exif_applies_before_portrait_fit(self):
        with Image.new("RGB", (120, 60), "red") as img:
            img.paste("blue", (60, 0, 120, 60))
            exif = Image.Exif()
            exif[274] = 6
            content = encode(img, "JPEG", exif=exif)
        meta = import_image(content, self.path)
        self.assertEqual((meta["original_width"], meta["original_height"]), (120, 60))
        self.assertEqual((meta["oriented_width"], meta["oriented_height"]), (60, 120))
        self.assertEqual(meta["crop_box"], [0, 0, 60, 120])
        with Image.open(self.path) as result:
            self.assertGreater(result.getpixel((256, 0))[0], 240)
            self.assertGreater(result.getpixel((256, 511))[2], 240)
            self.assertFalse(result.getexif())

    def test_portrait_keeps_full_height_and_adds_only_transparent_sides(self):
        with Image.new("RGB", (760, 1280), "white") as img:
            img.paste("red", (0, 0, 760, 10))
            img.paste("blue", (0, 1270, 760, 1280))
            meta = import_image(encode(img, "PNG"), self.path)
        self.assertEqual(meta["crop_box"], [0, 0, 760, 1280])
        self.assertEqual(meta["content_box"], [104, 0, 408, 512])
        with Image.open(self.path) as result:
            self.assertEqual(result.getchannel("A").getbbox(), (104, 0, 408, 512))
            self.assertEqual(result.getpixel((0, 256))[3], 0)
            self.assertEqual(result.getpixel((110, 256))[3], 255)
            self.assertEqual(result.getpixel((256, 0))[:3], (255, 0, 0))
            self.assertEqual(result.getpixel((256, 511))[:3], (0, 0, 255))

    def test_webp_and_paletted_png(self):
        with Image.new("RGBA", (16, 16), (10, 20, 30, 90)) as img:
            meta = import_image(encode(img, "WEBP", lossless=True), self.path)
            self.assertEqual(meta["source_format"], "WEBP")
        with Image.open(self.path) as result:
            self.assertEqual(result.getpixel((256, 256))[3], 90)
        with Image.new("P", (4, 4)) as img:
            content = encode(img, "PNG", transparency=0)
        import_image(content, self.path)
        with Image.open(self.path) as result:
            self.assertEqual(result.getpixel((256, 256))[3], 0)

    def test_bad_data_limits_and_failed_replace_preserve_previous(self):
        self.path.write_bytes(b"previous")
        with Image.new("RGB", (18, 18), "blue") as img:
            good = encode(img, "PNG")
            invalid = [b"", b"not an image", good[:35], encode(img, "BMP")]
            with Image.new("RGB", (18, 18), "green") as second:
                invalid.append(encode(img, "PNG", save_all=True, append_images=[second]))
        with Image.new("RGB", (8193, 1)) as img:
            invalid.append(encode(img, "PNG"))
        for content in invalid:
            with self.subTest(length=len(content)), self.assertRaises(ValueError):
                import_image(content, self.path)
            self.assertEqual(self.path.read_bytes(), b"previous")
        with patch("mymod.generation.MAX_IMAGE_BYTES", 10), self.assertRaisesRegex(ValueError, "16 MiB"):
            import_image(good, self.path)
        with patch("mymod.generation.os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            import_image(good, self.path)
        self.assertEqual(self.path.read_bytes(), b"previous")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == "__main__":
    unittest.main()
