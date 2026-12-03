"""Compose a single portrait from a role context and independently supported visual details."""

import re
import unicodedata

from .portrayal_catalog import ATTENTION, FEATURE_LABELS, KEEPER_BODY, OUTFIELD_BODY, ROLE_FRAMES, SHARED_DIRECTIONS
from .profile_data import ATTRIBUTE_LABELS, attribute_key, attribute_range


VERSION = "fragments-v3"
ACTIVE_FLOOR = 12
MIN_MARGIN = 2

# Match a full position phrase before a shorter one (e.g. defensive midfielder).
_ROLE_PATTERNS = {
    "keeper": r"门将|門將|守门员|守門員|\b(?:gk|goalkeeper|keeper)\b",
    "defender": (r"后卫|後衛|中卫|中衛|边卫|邊衛|翼卫|翼衛|后腰|後腰|防守型中[场場]|清道夫|"
                 r"\b(?:defensive\s+midfield(?:er)?|centre[ -]back|center[ -]back|full[ -]?back|wing[ -]?back|"
                 r"defender|sweeper(?!\s+keeper)|d[clr]?|wb[lr]?|[clr]b|dm|sw)\b"),
    "midfielder": r"中场|中場|前腰|\b(?:midfield(?:er)?|am[clr]?|m[clr]?|cm)\b",
    "forward": r"前锋|前鋒|中锋|中鋒|边锋|邊鋒|\b(?:striker|forward|winger|stc?|fc?|fw)\b",
}
_ROLES = re.compile("|".join(f"(?P<{role}>{pattern})" for role, pattern in _ROLE_PATTERNS.items()), re.I)


def position_roles(raw):
    if not isinstance(raw, str):
        return set()
    return {match.lastgroup for match in _ROLES.finditer(unicodedata.normalize("NFKC", raw))}


def kit_role(player):
    position = (player.get('football_profile') or {}).get('position')
    return 'keeper' if 'keeper' in position_roles(position) else 'outfield'


def _context(profile):
    evidence = []
    options = {}
    for field, label in (("position", "位置"), ("role", "角色")):
        raw = profile.get(field)
        if isinstance(raw, str) and raw.strip():
            evidence.append({"path": "football_profile." + field, "label": label, "value": raw})
            options[field] = position_roles(raw)
    positions = options.get("position", set())
    duties = options.get("role", set())
    candidates = positions or duties
    if len(candidates) == 1:
        role = next(iter(candidates))
        basis = "按资料中的位置或角色安排拍摄地点。"
    elif len(duties) == 1 and duties <= positions:
        role = next(iter(duties))
        basis = "多个位置类别中，按已记录的明确角色安排拍摄地点。"
    else:
        role = "unknown"
        basis = "位置资料未能确定单一类别，采用通用场地。"
    return role, sorted(candidates), evidence, basis


def _observations(attributes, needed):
    readings = {}
    disputed = set()
    if not isinstance(attributes, dict):
        return readings
    for original, raw in attributes.items():
        key = original if original in ATTRIBUTE_LABELS else attribute_key(original)
        if key not in needed or key in disputed:
            continue
        interval = attribute_range(raw)
        if interval is None:
            continue
        if key in readings:
            if readings[key]["interval"] != list(interval):
                del readings[key]
                disputed.add(key)
            continue
        readings[key] = {"path": "football_profile.attributes." + original, "label": ATTRIBUTE_LABELS[key],
                         "value": raw, "interval": list(interval)}
    return readings


def _choose(features, readings, shared_key):
    totals = {}
    floors = {}
    evidence = []
    for feature in features:
        present = [readings[k] for k in feature.attributes if k in readings]
        evidence.extend(present)
        if len(present) == len(feature.attributes):
            intervals = [e["interval"] for e in present]
            totals[feature.key] = (sum(v[0] for v in intervals), sum(v[1] for v in intervals))
            floors[feature.key] = min(v[0] for v in intervals)
    # Compare sums exactly; report means in FM's original 1–20 units.
    means = {key: [round(lo / 3, 2), round(hi / 3, 2)] for key, (lo, hi) in totals.items()}
    result = {"selected": "neutral", "intensity": "neutral", "support_intervals": means,
              "comparison_margin": None, "evidence": evidence}
    if not features:
        return {**result, "reason": "ambiguous_role", "basis": "门将与外场位置并存，暂省略身体姿态。"}
    if not totals:
        return {**result, "reason": "incomplete", "basis": "没有一组具备三个完整读数。"}
    best = max(totals, key=lambda key: totals[key][0])
    lower = totals[best][0]
    rivals = [upper for key, (_, upper) in totals.items() if key != best]
    if rivals:
        margin = lower - max(rivals)
        result["comparison_margin"] = round(margin / 3, 2)
        if margin < MIN_MARGIN * 3:
            if min(floors.values()) >= ACTIVE_FLOOR:
                return {**result, "selected": shared_key, "intensity": "active", "reason": "shared",
                        "basis": "两组均无足够相对优势，各项下界均达到12，共同支持这个接球瞬间的拍摄姿态。"}
            if margin <= 0:
                return {**result, "reason": "overlap", "basis": "本项候选的支持区间相接或重叠。"}
            return {**result, "reason": "close", "basis": "候选组合的均值区间相隔不足2分。"}
        basis = f"组合均值下界领先另一组上界{margin / 3:.2f}分。"
    elif lower < ACTIVE_FLOOR * 3:
        return {**result, "reason": "insufficient_comparison", "basis": "只读到一个完整组合，难以判断低值的相对特点。"}
    else:
        basis = f"这是唯一完整组合，三项均值下界为{lower / 3:.2f}。"
    feature = next(f for f in features if f.key == best)
    basis = "、".join(ATTRIBUTE_LABELS[k] for k in feature.attributes) + f"共同支持“{feature.label}”。" + basis
    active = floors[best] >= ACTIVE_FLOOR
    return {**result, "selected": best, "intensity": "active" if active else "restrained",
            "reason": "supported" if active or not rivals else "relative", "basis": basis}


def derive_portrayal(player: dict, style: str) -> dict:
    """Use a fixed studio pose or select a match pose and gaze from the profile."""
    if style not in ("studio", "match"):
        raise ValueError("人物表现需要 studio 或 match 照片样式。")
    profile = player.get("football_profile") or {}
    role, candidates, role_evidence, context_basis = _context(profile)
    context_meta = {"version": VERSION, "role_context": role, "role_candidates": candidates,
                    "position_context": profile.get("position") or profile.get("role"), "comparison_margin": None}
    if style == "studio":
        pose = "近正面自然站立，双肩放松，平视镜头。"
        basis = "定妆照采用固定姿态。"
        context = {"slot": "context", "key": "studio_fixed", "text": pose,
                   "intensity": "neutral", "evidence": [], "basis": basis}
        return {**context_meta, "selected": "studio_fixed", "reason": "studio_fixed", "intensity": "neutral",
                "text": pose, "basis": basis, "evidence": [], "segments": [context], "slots": {}, "support_intervals": {}}
    body = KEEPER_BODY if role == "keeper" else OUTFIELD_BODY
    if role == "unknown" and "keeper" in candidates:
        body = ()
    groups = {"body": body, "attention": ATTENTION}
    needed = {k for features in groups.values() for f in features for k in f.attributes}
    readings = _observations(profile.get("attributes"), needed)
    slots = {"body": _choose(body, readings, "keeper_ready" if role == "keeper" else "receive"),
             "attention": _choose(ATTENTION, readings, "scan")}
    frame, outlet = ROLE_FRAMES[role]
    details = []
    for slot, choice in slots.items():
        if choice["selected"] == "neutral":
            continue
        key = choice["selected"]
        if key in SHARED_DIRECTIONS:
            direction = SHARED_DIRECTIONS[key]["match"]
            evidence = choice["evidence"]
        else:
            feature = next(f for f in groups[slot] if f.key == key)
            direction = getattr(feature, choice["intensity"])
            evidence = [readings[k] for k in feature.attributes]
        details.append({"slot": slot, "key": key, "text": direction.format(outlet=outlet), "basis": choice["basis"],
                        "intensity": choice["intensity"], "evidence": evidence})
    context = {"slot": "context", "key": role, "intensity": "neutral", "text": frame, "evidence": role_evidence,
               "basis": context_basis + "地点与瞬间由拍摄设定。"}
    segments = [context, *details]
    selected = "composed" if details else "neutral"
    return {**context_meta, "selected": selected, "reason": selected,
            "intensity": "active" if any(s["intensity"] == "active" for s in details) else "restrained" if details else "neutral",
            "text": "".join(s["text"] for s in segments),
            "basis": context["basis"] + "肩姿：" + slots["body"]["basis"] + " 视线：" + slots["attention"]["basis"],
            "evidence": list(readings.values()), "segments": segments, "slots": slots,
            "support_intervals": {k: v for choice in slots.values() for k, v in choice["support_intervals"].items()}}
