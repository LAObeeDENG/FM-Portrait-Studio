"""Build portrait briefs and turn a provider's image into a previewable PNG."""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageOps, UnidentifiedImageError

from .portrayal import derive_portrayal, kit_role
from .profile_data import APPEARANCE_DETAILS, ATTRIBUTE_LABELS, appearance_text, attribute_key, get_path


MAX_IMAGE_BYTES = 16 * 1024 * 1024
MAX_IMAGE_SIDE = 8192
MAX_IMAGE_PIXELS = 24_000_000
OUTPUT_SIDE = 512

_SOURCES = {
    "synthetic": "虚构示例",
    "user_provided": "玩家提供",
    "game_read": "游戏读取",
}
_DETAIL_PATHS = {"appearance." + key for key in APPEARANCE_DETAILS}
_APPEARANCE = {
    "skin_colour": "肤色",
    "hair_colour": "发色",
    "hair_length": "头发长度",
    "hair_style": "发型",
    "eye_colour": "眼色",
    "facial_hair": "胡须",
    "facial_hair_style": "胡须造型",
    "facial_hair_colour": "胡须颜色",
    "skin_details": "皮肤细节",
    "height_cm": "身高（厘米）",
    "weight_kg": "体重（公斤）",
    "body_type": "体型",
}
_SOURCE_LABELS = {"game_read": "游戏自动读取", "game_screen": "游戏画面核对", "user_provided": "人工补充",
                  "derived": "由已知资料计算", "unknown": "未知", "synthetic": "虚构示例"}
_PROFILE_FIELDS = {
    "name": "姓名", "player_id": "人物 ID", "game_version": "游戏版本", "save_context": "存档上下文",
    "is_newgen": "已确认随机人", "portrait_target_id": "头像目标 ID", "save_date": "存档日期",
    "date_of_birth": "出生日期", "age": "存档年龄（岁）", "gender": "性别", "nationality": "国籍", "club": "球队",
    "football_profile.position": "位置", "football_profile.style": "球风",
    "football_profile.role": "角色", "football_profile.traits": "球员习惯", "football_profile.preferred_foot": "惯用脚",
    **{"appearance." + k: label for k, label in _APPEARANCE.items()},
    "kit_reference.primary_colour": "球衣主色", "kit_reference.secondary_colour": "球衣辅色", "kit_reference.badge": "队徽参考",
}
_INTERNAL_FACTS = {"player_id", "game_version", "save_context", "is_newgen", "portrait_target_id"}
_STUDIO = (
    "拍一张写实的俱乐部定妆照。平视机位，从完整头顶拍到上胸，面孔居中，留少量裁切空间。",
    "使用柔和均匀光线与中性浅灰背景。",
)
_MATCH = (
    "写实赛场近景抓拍，定格上述瞬间。完整头顶至上胸入镜。",
    "自然球场光，虚化草地或看台，全身和足球可在画外。",
)
PROMPT_VERSION = "portrait-v22"
_MODEL_PATHS = {"age", "gender", "nationality", "club", "football_profile.position",
                *["appearance." + key for key in _APPEARANCE],
                "kit_reference.primary_colour", "kit_reference.secondary_colour", "kit_reference.badge"}


def _scalar(value: object) -> str | int | float | None:
    if isinstance(value, str):
        return value.strip() or None
    if type(value) in (int, float):
        return value
    return None


def _save_age(player: dict) -> int | None:
    try:
        birth = date.fromisoformat(player["date_of_birth"])
        current = date.fromisoformat(player["save_date"])
    except (TypeError, ValueError, KeyError):
        return None
    if current < birth:
        return None
    return current.year - birth.year - ((current.month, current.day) < (birth.month, birth.day))


def profile_fields(player: dict) -> list[dict]:
    """Describe individual values and their recorded sources; raw range strings are preserved."""
    labels = _PROFILE_FIELDS.copy()
    attributes = (player.get("football_profile") or {}).get("attributes") or {}
    if not isinstance(attributes, dict):
        raise ValueError("足球属性应按“属性名称 → 数值”填写。")
    for key in attributes:
        labels["football_profile.attributes." + key] = "足球属性 · " + ATTRIBUTE_LABELS.get(attribute_key(key), key)
    provenance = player.get("provenance") or {}
    sources = provenance.get("fields")
    sources = sources if isinstance(sources, dict) else {}
    previous_observation = provenance.get("runtime_observation")
    runtime = previous_observation.get("fields", {}) if isinstance(previous_observation, dict) else {}
    runtime = runtime if isinstance(runtime, dict) else {}
    computed_age = _save_age(player)
    rows = []
    for path, label in labels.items():
        value = get_path(player, path)
        if path in _DETAIL_PATHS:
            value = appearance_text(value)
        if path == "is_newgen" and isinstance(value, bool):
            value = "是" if value else "否"
        if path == "football_profile.traits" and isinstance(value, list):
            value = "、".join(item for item in value if isinstance(item, str)) or None
        if path == "gender" and isinstance(value, str):
            value = {"male": "男", "female": "女"}.get(value, value)
        if path == "age" and computed_age is not None:
            value = computed_age
        value = _scalar(value)
        meta = sources.get(path)
        record = meta if isinstance(meta, dict) else {}
        source = record.get("source")
        evidence = record.get("evidence") or ""
        inputs = record.get("inputs") or []
        if value is None:
            source = "unknown"
        elif path == "age" and computed_age is not None:
            source = "derived"
            inputs = ["date_of_birth", "save_date"]
        elif not isinstance(source, str) or source not in _SOURCE_LABELS:
            if path in ("name", "player_id") and str(runtime.get(path)) == str(value):
                source, evidence = "game_read", "原生球员资料页身份绑定"
            elif path == "save_context" and runtime.get(path) == value:
                source, evidence = "user_provided", "原生面板使用已单独核对的存档配置"
            elif player.get("source") in ("user_provided", "synthetic"):
                source = player["source"]
            else:
                source = "unknown"
        rows.append({"path": path, "label": label, "value": value, "source": source,
                     "source_label": _SOURCE_LABELS[source], "evidence": evidence, "inputs": inputs})
    by_path = {row["path"]: row for row in rows}
    for row in rows:
        if row["source"] == "derived":
            inputs = [by_path[path] for path in row["inputs"] if path in by_path]
            if inputs:
                row["source_label"] += "（" + "，".join(f"{item['label']}：{item['source_label']}" for item in inputs) + "）"
    return rows


def resolve_identity_mode(use_reference: bool | None = None, identity_mode: str | None = None, *,
                          use_original_portrait: bool = False) -> str:
    if use_reference is not None and not isinstance(use_reference, bool):
        raise ValueError("旧图参考选项必须为布尔值。")
    if identity_mode is None:
        identity_mode = "preserve" if use_reference else "redesign"
    if identity_mode not in ("preserve", "redesign"):
        raise ValueError("面孔设计请选择保留身份（preserve）或重新设计（redesign）。")
    if use_reference is not None and use_reference != (identity_mode == "preserve"):
        raise ValueError("身份模式与旧图参考选项不一致。")
    if not isinstance(use_original_portrait, bool):
        raise ValueError("原游戏头像参考选项须为布尔值。")
    if use_original_portrait and identity_mode != "redesign":
        raise ValueError("游戏原头像仅用于重新设计；保留相貌使用已采用的真人身份图。")
    return identity_mode


def build_prompt(player: dict, style: str, use_reference: bool | None = None, *,
                 identity_mode: str | None = None, kit_reference: dict | None = None,
                 use_original_portrait: bool = False) -> dict:
    """Compose clean model input; keep source data and portrayal reasoning locally."""
    if style not in ("studio", "match"):
        raise ValueError("照片风格请选择定妆照（studio）或赛场近景（match）。")
    identity_mode = resolve_identity_mode(use_reference, identity_mode, use_original_portrait=use_original_portrait)
    rows = profile_fields(player)
    if player.get("source") == "game_read":
        rows = [row for row in rows if not row["path"].startswith("appearance.")
                or row["source"] in ("game_read", "derived")]
    legacy_kit = player.get("kit_reference") or {}
    if kit_reference is not None or (legacy_kit and legacy_kit.get("role", "outfield") != kit_role(player)):
        rows = [row for row in rows if not row["path"].startswith("kit_reference.")]
    source = _SOURCES.get(player.get("source"))
    facts = {}
    warnings = []

    if player.get("source") == "game_read" or any((player.get("provenance") or {}).get(k) for k in ("fields", "runtime_observation")):
        source = "见各项资料标注"
    if source:
        facts["资料来源"] = source
    else:
        warnings.append("资料来源尚未标明。")
    fact_sources = {}
    for row in rows:
        if row["path"] not in _INTERNAL_FACTS and row["value"] is not None:
            facts[row["label"]] = row["value"]
            fact_sources[row["label"]] = row["source_label"]
    age_from_dates = _save_age(player)
    reported_age = _scalar(player.get("age"))
    if age_from_dates is not None:
        facts["年龄依据"] = "按存档日期与出生日期计算"
    elif reported_age is not None:
        facts["年龄依据"] = fact_sources.get("存档年龄（岁）", "来源待核对")
    if age_from_dates is not None and reported_age is not None and str(age_from_dates) != str(reported_age):
        warnings.append("填写的年龄与日期不符，描述已使用出生日期及存档日期计算的年龄。")
    missing = [label for label in ("存档年龄（岁）", "肤色", "发色", "发型", "体型") if label not in facts]
    if missing:
        handling = "，沿用已采用身份参考。" if identity_mode == "preserve" else "，这些项目保留创作空间。"
        warnings.append("未提供" + "、".join(missing) + handling)
    portrayal = derive_portrayal(player, style)
    photography = list(_STUDIO if style == "studio" else _MATCH)
    clothing = "穿简洁素色足球球衣，无文字、无徽标。"
    if kit_reference is not None:
        description = kit_reference.get("description") or ""
        if kit_reference.get("image_path"):
            clothing = "kit.png 只参考球衣的配色、领口、肩部和纹样，忽略图中人物的脸与体貌。"
            if description:
                clothing += description
        elif description:
            clothing = "球衣：" + description
    elif "球衣主色" in facts or "球衣辅色" in facts or "队徽参考" in facts:
        clothing = "按已知配色和队徽参考穿球衣。"
    photography.extend((
        clothing,
        "真实人像摄影质感，保留自然的皮肤纹理、细微毛孔、肤色变化和发丝细节。"
        if style == "studio" else "真实赛场摄影风格，保留自然的皮肤纹理。",
        "方形构图，面部对焦清晰。",
    ))
    age = facts.get("存档年龄（岁）")
    if identity_mode == "preserve":
        maturity = f"，依据当前年龄（{age}岁）自然呈现面部成熟度与皮肤状态的变化" if age is not None else ""
        identity = [
            "以已采用的人像为身份参考，为同一名球员拍摄新的照片。",
            f"保持脸型、五官比例和个人辨识度{maturity}。",
            "沿用未发生变化的外貌特征，穿着本次指定的球衣。",
        ]
    else:
        if use_original_portrait:
            identity = [
                "以游戏原始3D头像（game-portrait.png）为造型参考，保留可辨认的脸部轮廓、五官布局、发型和胡须特征。",
                "将游戏人物转化为具有真实骨骼结构、自然皮肤纹理和细腻毛发质感的真人形象。",
                "具体外貌以人物资料为准，服装及光线按本次摄影要求呈现。",
            ]
        else:
            identity = ["根据人物资料设计具有个人辨识度的真人面孔，五官自然，保留细微的不对称感。"]
        if age is not None:
            identity.append(f"面部轮廓、皮肤状态和神态符合{age}岁的年龄特征。")
    if "国籍" in facts:
        identity.append("国籍仅作背景，不据此指定族裔。")
    if "身高（厘米）" in facts or "体重（公斤）" in facts or "体型" in facts:
        identity.append("肩颈和上身比例符合球员的身高、体重及体型。")
    # Partial observations retain the last colour locally even after hair is removed.
    model_paths = _MODEL_PATHS.copy()
    if str(facts.get("头发长度", "")).casefold() in ("光头", "bald"):
        model_paths.difference_update(("appearance.hair_colour", "appearance.hair_style"))
    if str(facts.get("胡须", "")).casefold() in ("无胡须", "none"):
        model_paths.difference_update(("appearance.facial_hair_colour", "appearance.facial_hair_style"))
    lines = []
    for row in rows:
        if row['path'] in model_paths and row['value'] is not None:
            label = "年龄（岁）" if row['path'] == 'age' else row['label']
            # Observation qualifiers belong to sources.md; the observed colour is enough here.
            value = row['value']
            if isinstance(value, str):
                value = value.replace("（按原3D头像画面观察）", "")
            lines.append(f"{label}：{value}")
    directions = [portrayal['text'], *photography, *identity]
    text = ("人物设定\n" + "\n".join(lines or ["未知外貌细节自然设计。"])
            + "\n\n人物表现\n" + portrayal['text']
            + "\n\n摄影要求\n" + "\n".join(photography)
            + "\n\n身份要求\n" + "\n".join(identity))
    return {"text": text, "facts": facts, "creative_direction": directions, "warnings": warnings,
            "fact_sources": fact_sources, "style": style, "identity_mode": identity_mode,
            "use_original_portrait": use_original_portrait,
            "output_background": "opaque" if style == "studio" else "scene",
            "kit_reference": kit_reference.copy() if kit_reference is not None else None,
            "prompt_version": PROMPT_VERSION, "portrayal": portrayal, "photography": photography, "identity_direction": identity}


def validate_reference_roles(mode, roles):
    if any(role not in ("identity", "game_portrait", "kit") for role in roles) or len(set(roles)) != len(roles):
        raise ValueError("参考图用途须为 identity、game_portrait 或 kit，每种最多一张。")
    if mode == "preserve" and "game_portrait" in roles:
        raise ValueError("游戏原头像只可在重新设计时作为造型参考。")
    if mode == "preserve" and "identity" not in roles:
        raise ValueError("保留身份需要该球员已认可的参考头像。")
    if mode == "redesign" and "identity" in roles:
        raise ValueError("重新设计请移除旧身份参考图。")


def attached_reference_roles(brief, paths):
    """Read purposes in adapter input order and keep each file paired with its recorded purpose."""
    if "references" not in brief:
        if brief.get("use_original_portrait"):
            raise ValueError("缺少已勾选的游戏原头像附件。")
        return None
    refs = brief["references"]
    if len(refs) != len(paths):
        raise ValueError("参考图数量与请求记录不一致。")
    roles = [ref["purpose"] for ref in refs]
    validate_reference_roles(brief["identity_mode"], roles)
    if brief.get("use_original_portrait", False) != ("game_portrait" in roles):
        raise ValueError("游戏原头像选项与请求附件不一致，请重新准备描述。")
    for path, ref in zip(paths, refs):
        source = Path(ref["path"]).parts
        if path.name != ref["filename"] and path.parts[-len(source):] != source:
            raise ValueError("参考图文件与请求记录的用途不一致。")
    return roles


class GenerationProvider(Protocol):
    """A future API adapter returns encoded bytes for the shared import path."""

    def generate(self, brief: dict, *, model_id: str, reference_images: tuple[Path, ...]) -> bytes: ...


class ManualProvider:
    """Receive a manually generated result or explain the handoff still required."""

    def __init__(self, content: bytes | None = None):
        self.content = content

    def generate(self, brief: dict, reference_image: Path | None = None, *,
                 model_id: str = "manual", reference_images: tuple[Path, ...] = ()) -> bytes:
        # Legacy callers can pass the single accepted portrait as a positional argument.
        refs = ((reference_image,) if reference_image is not None else ()) + reference_images
        if model_id != "manual":
            raise ValueError("手动导入使用 manual 模型。")
        mode = brief.get("identity_mode")
        roles = attached_reference_roles(brief, refs)
        if roles is None and mode == "preserve" and not refs:
            raise ValueError("保留身份需要该球员已认可的参考头像。")
        if roles is None and mode == "redesign" and refs:
            raise ValueError("重新设计请仅使用人物资料，移除旧身份参考图。")
        if self.content is None:
            raise ValueError("尚未配置生图 API。请复制描述，按请求附上对应的人物或球衣参考，手动生成后导入图片。")
        return self.content


def _read_frame(stream: io.BytesIO) -> tuple[Image.Image, int, int, str]:
    try:
        with Image.open(stream) as probe:
            width, height = probe.size
            source_format = probe.format
            if source_format not in ("PNG", "JPEG", "WEBP"):
                raise ValueError("仅支持 PNG、JPEG 和 WebP 图片。")
            if max(width, height) > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
                raise ValueError("图片过大，每边最多 8192 像素，整图最多 2400 万像素。")
            if getattr(probe, "is_animated", False):
                raise ValueError("请导入单张静态图片，动画包含多个画面。")
            probe.verify()
        stream.seek(0)
        with Image.open(stream) as src:
            ImageOps.exif_transpose(src, in_place=True)
            has_alpha = "A" in src.getbands() or "transparency" in src.info
            return src.convert("RGBA" if has_alpha else "RGB"), width, height, source_format
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("图片损坏、尺寸超限或格式无法识别，请重新导出静态 PNG、JPEG 或 WebP。") from exc


def import_image(content: bytes, destination: Path) -> dict:
    """Normalize orientation, preserve tall compositions, and publish a square PNG."""
    if not isinstance(content, bytes) or not content:
        raise ValueError("没有收到图片内容，请重新选择文件。")
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError("图片文件超过 16 MiB，请缩小后再导入。")
    with io.BytesIO(content) as stream:
        frame, width, height, source_format = _read_frame(stream)
    with frame:
        oriented_width, oriented_height = frame.size
        source_width = min(frame.size)
        left = (oriented_width - source_width) // 2
        box = (left, 0, left + source_width, oriented_height)
        photo_width = max(1, round(OUTPUT_SIDE * source_width / oriented_height))
        offset = (OUTPUT_SIDE - photo_width) // 2
        photo = frame.resize((photo_width, OUTPUT_SIDE), Image.Resampling.LANCZOS, box=box)
        if photo_width < OUTPUT_SIDE:
            with photo:
                result = Image.new("RGBA", (OUTPUT_SIDE, OUTPUT_SIDE))
                result.paste(photo, (offset, 0))
        else:
            result = photo
        with result:
            result.info.clear()
            with io.BytesIO() as output:
                result.save(output, format="PNG")
                encoded = output.getvalue()
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as output_file:
            tmp_path = Path(output_file.name)
            output_file.write(encoded)
            output_file.flush()
            os.fsync(output_file.fileno())
        os.replace(tmp_path, destination)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    if oriented_height > oriented_width:
        hint = "竖图保留完整原构图，等比缩入方形，侧边留白透明。"
    elif oriented_width > oriented_height:
        hint = "横图已居中裁去两侧，请检查面部是否完整。"
    else:
        hint = "原图为方形，保留完整画面。"
    return {
        "original_width": width, "original_height": height, "source_format": source_format,
        "oriented_width": oriented_width, "oriented_height": oriented_height,
        "width": OUTPUT_SIDE, "height": OUTPUT_SIDE, "sha256": hashlib.sha256(encoded).hexdigest(),
        "crop_box": list(box), "content_box": [offset, 0, offset + photo_width, OUTPUT_SIDE], "crop_hint": hint,
    }
