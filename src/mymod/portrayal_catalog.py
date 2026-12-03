"""Photographic directions for one incoming pass. Body and attention own separate details."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Feature:
    key: str
    label: str
    attributes: tuple[str, str, str]
    active: str
    restrained: str


OUTFIELD_BODY = (
    Feature("turn", "肩线侧转", ("dribbling", "agility", "balance"),
            "一侧肩膀往后收，胸口向侧面打开。", "肩线刚向一侧转了一点。"),
    Feature("step", "上身前移", ("acceleration", "pace", "off_the_ball"),
            "重心正往前移，上身前倾，后侧肩膀跟着送出。", "上身刚刚前倾，双肩仍然放松。"),
)
KEEPER_BODY = (
    Feature("set", "压低重心", ("reflexes", "agility", "acceleration"),
            "重心压低，上身前倾，两肩处在同一高度。", "上身稍稍压低，双肩放松。"),
    Feature("hold", "稳住肩线", ("positioning", "balance", "strength"),
            "身体正对来球的路线，双肩平稳展开。", "胸口朝前，肩线保持水平。"),
)
ATTENTION = (
    Feature("outlet", "寻找接应点", ("vision", "passing", "first_touch"),
            "脸稍稍侧转，目光落向{outlet}。", "目光轻轻抬向{outlet}。"),
    Feature("ball", "留意来球", ("anticipation", "concentration", "decisions"),
            "下颌微收，目光跟着来球。", "视线落在身前正靠近的球上。"),
)
SHARED_DIRECTIONS = {
    "receive": {"label": "侧肩迎接来球", "match": "迎接来球时上身稍向前倾，一肩随之转开。"},
    "keeper_ready": {"label": "门前站稳待球", "match": "上身略压低，胸口朝向来球，双肩平齐。"},
    "scan": {"label": "球到之前看接应", "match": "下颌轻抬，视线越过来球，落在{outlet}身上。"},
}
FEATURE_LABELS = {f.key: f.label for f in (*OUTFIELD_BODY, *KEEPER_BODY, *ATTENTION)}
FEATURE_LABELS.update({key: item["label"] for key, item in SHARED_DIRECTIONS.items()})


# Both attribute slots share this one instant. Only the attention slot names a gaze target.
ROLE_FRAMES = {
    "keeper": ("球门前，队友的回传正沿草皮滚近。", "禁区外接应的边后卫"),
    "defender": ("本方后场，队友的回传正靠近身前。", "边线附近接应的队友"),
    "midfielder": ("中场接应时，横传正朝身前过来。", "另一侧空当里的队友"),
    "forward": ("禁区前沿，队友的横传正来到身前。", "禁区内接应的队友"),
    "unknown": ("场上，队友传出的球正靠近身前。", "附近接应的队友"),
}
