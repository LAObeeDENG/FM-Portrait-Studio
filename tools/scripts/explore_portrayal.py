"""Print the offline comparison using the same derivation as the portrait brief."""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tools')]
from mymod.portrayal import FEATURE_LABELS, derive_portrayal


def main():
    fixture = json.loads((ROOT / "tools/examples/portrayal_cases.json").read_text(encoding="utf-8"))
    print(fixture["description"])
    for case in fixture["cases"]:
        profile = case["football_profile"]
        player = {**fixture["player"], "football_profile": profile}
        print()
        print(case["label"])
        print("输入　" + profile["position"] + "，" + "，".join(f"{k} {v}" for k, v in profile["attributes"].items()))
        print("定妆　" + derive_portrayal(player, "studio")["text"])
        match = derive_portrayal(player, "match")
        print("赛场　" + match["text"])
        print("位置　" + match["role_context"] + "　" + match["segments"][0]["basis"])
        for slot, title in (("body", "肩姿"), ("attention", "视线")):
            choice = match["slots"][slot]
            label = FEATURE_LABELS.get(choice["selected"], "省略")
            margin = choice["comparison_margin"]
            difference = f"（比较差 {margin}）" if margin is not None else ""
            print(f"{title}　{label} / {choice['intensity']}　{choice['basis']}{difference}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
