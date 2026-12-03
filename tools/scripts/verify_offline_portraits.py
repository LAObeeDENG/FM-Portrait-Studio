"""Replay save-file samples through the existing prompt builder, without Store writes."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tools')]
from mymod.generation import build_prompt
from mymod.offline_trial import adapt_player
from mymod.portrayal import FEATURE_LABELS, VERSION
from scripts.probe_offline_save import DEFAULT_OUTPUT, OFFLINE_ROOT

LEGACY_LABELS = {"carry": "持球变向", "receive": "接应横传", "track": "跟随跑位",
                 "set": "门前封角", "neutral": "自然姿态"}
LABELS = {**LEGACY_LABELS, **FEATURE_LABELS, "composed": "特性片段组合"}


def replay(probe):
    records = probe.get("players") or []
    if not records:
        raise ValueError("探测文件中没有球员样本。")
    samples = []
    seen = set()
    coverage = probe.get("portrayal_coverage", {})
    expected = {str(value): key for key, value in coverage.get("example_ids", {}).items()}
    expected.update({str(key): value for key, value in coverage.get("target_moments", {}).items()})
    for record in records:
        player = adapt_player(record, probe)
        uid = player["player_id"]
        if uid in seen:
            raise ValueError(f"重复游戏ID：{uid}")
        seen.add(uid)
        prompts = {style: build_prompt(player, style, identity_mode="redesign") for style in ("studio", "match")}
        selection = prompts["match"]["portrayal"]["selected"]
        if coverage.get("version") == VERSION and uid in expected and selection != expected[uid]:
            raise ValueError(f"{uid} 的统一转换与存档覆盖统计不一致。")
        samples.append({"player": player, "prompts": prompts})
    return samples


def render_report(probe, samples):
    info = probe["metadata"]
    lines = ["# 实际存档的离线照片描述试验", "",
             f"存档：{info.get('save_name')}；日期 {info.get('date')}；构建 {info.get('build')}。",
             f"读取 {probe.get('players_count')} 名球员，fmsave {probe.get('parser_version')}，"
             f"strict={probe.get('strict')}，known_build={info.get('known_build')}。",
             f"存档 SHA256：`{probe['sha256']}`，读取前后未变。", "",
             "以下来自实际存档文件，不是开发假数据。解析器尚未全面验证此构建；"
             "结构通过不代表所有字段语义已验证。样本用于离线描述比较，未导入现有人物库、未替换头像。",
             "所有描述调用现有 build_prompt，均为重新设计的试验文本，没有身份参考或生成请求ID；"
             "它们不能直接作为候选导入凭据。外貌未知保留未知，不由国籍/能力补造。", ""]
    coverage = probe.get("portrayal_coverage", {})
    if coverage:
        lines += [f"## 全存档覆盖（探测时 {coverage.get('version', '未知版本')}）", "",
                  f"下方人物描述使用 {VERSION}；全存档人数来自输入快照，版本不同时不能视为当前规则的覆盖结果。", "",
                  "| 选择 | 人数 |", "| --- | ---: |"]
        for key, count in coverage['selected_counts'].items():
            labels = LEGACY_LABELS if coverage.get('version', '').startswith('combination-') else LABELS
            lines.append(f"| {labels.get(key, key)} | {count} |")
        lines += ["", "样本按输入探测文件的方法定向选择，不代表随机抽样或方法准确率。",
                  "选样规则：" + coverage.get('selection_method', '见探测快照'),
                  "覆盖统计仅描述规则的选择情况，不代表图片效果或准确率；没有修改原始球员数值。", ""]
    for sample in samples:
        player, prompts = sample["player"], sample["prompts"]
        portrayal = prompts["match"]["portrayal"]
        lines += [f"## {player['name']} · {player['player_id']}", "",
                  f"{player.get('age', '未知')}岁；{player.get('club', '球队未知')}；"
                  f"{player['football_profile'].get('position', '位置未知')}。"
                  f"游戏ID取 unique_id；内部 uid={player['offline_source']['internal_uid']} 仅留作核对。", "",
                  "关键输入：" + "；".join(f"{e['label']} {e['value']}" for e in portrayal["evidence"]),
                  "组合支持：" + "；".join(f"{LABELS[key]} {span[0]}～{span[1]}" for key, span in portrayal["support_intervals"].items()),
                  f"选择：**{LABELS[portrayal['selected']]}**（{portrayal['reason']}）。", "",
                  "定妆：" + prompts["studio"]["portrayal"]["text"], "",
                  "赛场：" + portrayal["text"], "", "简短依据：" + portrayal["basis"], "",
                  f"完整模型描述：[定妆]({player['player_id']}/studio.txt) · [赛场]({player['player_id']}/match.txt)。", ""]
        for segment in portrayal.get('segments', []):
            lines += [f"- {segment['slot']} / {segment['key']}：{segment['text']} 依据：{segment['basis']}"]
        lines.append("")
    lines += ["## 读取器提示", ""]
    lines += [f"- {warning.get('type')}: {warning.get('message')}" for warning in probe.get("warnings", [])]
    return "\n".join(lines) + "\n"


def check_output_samples(output, samples):
    """Do not leave a former player's files mixed into a smaller/new sample set."""
    if not output.exists() or not any(output.iterdir()):
        return
    manifest = output / "trial.json"
    if not manifest.is_file():
        raise ValueError("输出目录已有其他文件，请通过 --output 指定独立空目录。")
    previous = json.loads(manifest.read_text(encoding="utf-8"))
    old_ids = {sample["player"]["player_id"] for sample in previous["samples"]}
    new_ids = {sample["player"]["player_id"] for sample in samples}
    if old_ids != new_ids:
        raise ValueError("本次人物集合与已有结果不同，请通过 --output 指定新的离线子目录，保留旧结果。")
    old_versions = {sample["prompts"]["match"]["portrayal"]["version"] for sample in previous["samples"]}
    new_versions = {sample["prompts"]["match"]["portrayal"]["version"] for sample in samples}
    if old_versions != new_versions:
        raise ValueError("转换版本已变，请通过 --output 指定新的离线子目录，保留旧版结果。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--output", type=Path, default=OFFLINE_ROOT / "portrayal/portrait_trial")
    args = parser.parse_args()
    data = args.input.read_bytes()
    probe = json.loads(data)
    samples = replay(probe)
    # Results can be reproduced in place, but never point outputs at the private live Store.
    output = args.output.resolve()
    offline_root = OFFLINE_ROOT.resolve()
    if not output.is_relative_to(offline_root) or output == offline_root:
        raise ValueError("离线输出须使用 local/offline_data 下的独立子目录。")
    check_output_samples(output, samples)
    report = render_report(probe, samples)
    output.mkdir(parents=True, exist_ok=True)
    for sample in samples:
        folder = output / sample["player"]["player_id"]
        folder.mkdir(exist_ok=True)
        (folder / "profile.json").write_text(json.dumps(sample["player"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        for style, prompt in sample["prompts"].items():
            (folder / f"{style}.txt").write_text(prompt["text"] + "\n", encoding="utf-8")
    result = {"scope": "isolated_offline_trial", "input_sha256": sha256(data).hexdigest(),
              "save_sha256": probe["sha256"], "metadata": probe["metadata"],
              "coverage": probe.get("portrayal_coverage"), "samples": samples}
    (output / "trial.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "report.md").write_text(report, encoding="utf-8")
    print(f"Offline replay: {len(samples)} real save samples.")
    print(output / "report.md")


if __name__ == "__main__":
    main()
