"""Adapt a read-only save probe for isolated portrait experiments, never the Store."""

from copy import deepcopy
from datetime import date
import re

from .profile_data import ATTRIBUTE_LABELS


POSITION_LABELS = {"DL": "D (L)", "DR": "D (R)", "WBL": "WB (L)",
                   "WBR": "WB (R)", "SW": "中后卫（清道夫）"}


def adapt_player(record: dict, probe: dict) -> dict:
    """Keep parser confidence and exact source fields alongside a prompt-compatible profile.

    unique_id is the UI identity; uid is only the parser's internal record key.
    This function intentionally supplies neither newgen proof nor a portrait target.
    """
    if probe.get("error") or probe.get("unchanged_after_read") is not True or probe.get("strict") is not True:
        raise ValueError("需要成功完成严格只读解析且存档前后校验一致的探测记录。")
    checksum = probe.get("sha256", "")
    if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("离线资料缺少有效存档 SHA256。")
    unique_id = record.get("unique_id")
    if type(unique_id) is not int or unique_id <= 0:
        raise ValueError("缺少游戏 unique_id；不能用内部 uid 或姓名代替。")
    metadata = probe.get("metadata") or {}
    if not metadata.get("game") or not metadata.get("build"):
        raise ValueError("离线资料缺少游戏/构建上下文。")
    if not isinstance(record.get("name"), str) or not record["name"].strip():
        raise ValueError("离线资料缺少人物姓名，不能用数字ID冒充姓名来源。")
    if not isinstance(metadata.get("save_name"), str) or not metadata["save_name"].strip():
        raise ValueError("离线资料缺少存档名，不能用哈希冒充原始存档名。")
    fields = {}
    player = {
        "key": f"offline-{checksum[:12]}-{unique_id}", "source": "game_read",
        "player_id": str(unique_id), "name": record["name"],
        "game_version": f"{metadata['game']} {metadata['build']}",
        "save_context": metadata["save_name"],
        "appearance": {}, "football_profile": {"attributes": {}},
        "offline_source": {
            "kind": "save_file", "scope": "isolated_trial", "save_sha256": checksum,
            "save_path": probe.get("save_path"), "parser_version": probe.get("parser_version"),
            "parser_source": probe.get("parser_source"), "known_build": metadata.get("known_build") is True,
            "internal_uid": record.get("uid"), "nation_id": record.get("nation_id"),
            "warnings": deepcopy(probe.get("warnings", [])),
            "confidence": "解析器结果；本脚本不表示字段已经游戏画面逐项验证。",
        },
        "provenance": {"fields": fields},
    }
    evidence = (f"只读存档 SHA256={checksum}；fmsave {probe.get('parser_version')}；"
                f"build={metadata['build']}；known_build={metadata.get('known_build')}")

    def observed(path, origin, *, source="game_read", inputs=None):
        fields[path] = {"source": source, "evidence": f"{evidence}；字段 {origin}"}
        if inputs:
            fields[path]["inputs"] = inputs

    for path, origin in (("player_id", "Player.unique_id"), ("name", "Player.name"),
                         ("game_version", "SaveInfo.game/build"), ("save_context", "SaveInfo.save_name")):
        observed(path, origin)
    dates = {}
    for path, raw, origin in (("save_date", metadata.get("date"), "SaveInfo.game_date"),
                              ("date_of_birth", record.get("birth_date"), "Player.birth_date")):
        if raw is not None:
            try:
                dates[path] = date.fromisoformat(raw)
            except (TypeError, ValueError) as error:
                raise ValueError(f"离线资料的 {path} 不是有效日期。") from error
            player[path] = dates[path].isoformat()
            observed(path, origin)
    if len(dates) == 2:
        current, birth = dates["save_date"], dates["date_of_birth"]
        if current < birth:
            raise ValueError("出生日期晚于存档日期。")
        player["age"] = current.year - birth.year - ((current.month, current.day) < (birth.month, birth.day))
        observed("age", "生日与存档日期计算", source="derived", inputs=["date_of_birth", "save_date"])
    if record.get("club_name"):
        player["club"] = record["club_name"]
        observed("club", "Player.club_name（所属俱乐部，不保证等于当前青年梯队）")
    height = record.get("height_cm")
    if type(height) is int and height > 0:
        player["appearance"]["height_cm"] = height
        observed("appearance.height_cm", "Player.height_cm")
    positions = record.get("natural_positions") or []
    if not isinstance(positions, list) or any(not isinstance(code, str) for code in positions):
        raise ValueError("natural_positions 应为位置代码列表。")
    if positions:
        player["football_profile"]["position"] = " / ".join(POSITION_LABELS.get(code, code) for code in positions)
        observed("football_profile.position", "Player.natural_positions（仅转换位置写法）")
    attributes = record.get("attributes") or {}
    if not isinstance(attributes, dict):
        raise ValueError("Player.attributes 应为1～20显示值字典。")
    for key, value in attributes.items():
        if key not in ATTRIBUTE_LABELS or value is None:
            continue
        if type(value) is not int or not 1 <= value <= 20:
            raise ValueError(f"Player.attributes.{key} 不是1～20显示值；不要传 raw_attributes。")
        player["football_profile"]["attributes"][key] = value
        observed("football_profile.attributes." + key, "Player.attributes." + key)
    return player
