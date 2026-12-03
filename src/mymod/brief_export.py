"""Export one request's manual materials or a two-style player brief."""

import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

from .generation import profile_fields
from .store import Store


_ATTACHMENTS = {
    'identity': ('reference.png', '人物身份参考，仅保留已采用面孔'),
    'game_portrait': ('game-portrait.png', '游戏原始 3D 头像，用于真人化造型参考'),
    'kit': ('kit.png', '服装参考，仅参考球衣'),
}


def _request_link(request):
    return f"http://127.0.0.1:8765/?player_key={request['player_key']}&request_id={request['id']}"


def export_request(store, request):
    """Publish a handoff once. Reopening an export preserves the player's edits."""
    if not re.fullmatch('[0-9a-f]{32}', request['id']):
        raise ValueError('请求编号无效。')
    folder = store.root / 'manual_exports' / request['id']
    player = request['player_snapshot']
    style = {'studio': '定妆照', 'match': '赛场近景'}[request['style']]
    refs = request.get('references', [])
    notes = []
    for ref in refs:
        attachment = _ATTACHMENTS.get(ref['purpose'])
        if not attachment or ref['filename'] != attachment[0]:
            raise ValueError('参考图文件名与记录的用途不符。')
        notes.append(f'{attachment[0]}　{attachment[1]}')
    readme = [f"{player['name']}（ID {player['player_id']}）· {style}", f"请求编号　{request['id']}", '',
              '复制 prompt.txt 全文交给生图工具。', *(notes or ['本次无需附图。']), '',
              '回图时，若游戏面板仍显示本次描述，点球衣设置下方的“导入候选”，预览满意后再点“采用到游戏”。', '',
              '如果已关窗或重新准备过描述，请用下方链接导回原请求。重新准备会产生新的请求编号。',
              '正常退出游戏，等辅助组件关闭后，在 run.py 所在目录运行 python -B -X utf8 run.py --dev。',
              '打开以下链接，核对请求编号后导入图片。完成后按 Ctrl+C 关闭开发后台，再进游戏预览、采用。',
              _request_link(request)]
    with store.lock:
        if folder.exists():
            names = ['prompt.txt', 'README.txt', *(ref['filename'] for ref in refs)]
            if all((folder / name).is_file() for name in names):
                return folder
            raise ValueError('已有素材包缺少文件。请先将其移走，再重新导出。')
        folder.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='.export-', dir=folder.parent) as staging:
            bundle = Path(staging) / 'bundle'
            bundle.mkdir()
            for ref in refs:
                try:
                    shutil.copyfile(store.root / ref['path'], bundle / ref['filename'])
                except FileNotFoundError:
                    raise ValueError(f"参考图 {ref['filename']} 的源文件缺失，无法导出。") from None
            (bundle / 'prompt.txt').write_bytes(request['text'].encode('utf-8'))
            (bundle / 'README.txt').write_text('\n'.join(readme) + '\n', encoding='utf-8')
            bundle.rename(folder)
    return folder


def _confirmed_newgen(player):
    uid = str(player.get("player_id")).removeprefix("r-")
    return (player["source"] != "synthetic" and player.get("is_newgen") is True
            and re.fullmatch(r"[1-9][0-9]{0,18}", uid) is not None
            and player.get("portrait_target_id") == f"r-{uid}"
            and player.get("portrait_evidence") == f"PersonPicture.PersonImage.m_imageAddressableID=newgen_{uid}")


def _cell(value):
    if value is None or value == "":
        return "—"
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _source_table(player, requests, notice):
    rows = profile_fields(player)
    lines = [f"# {player['name']}的资料来源", ""]
    if notice:
        lines.extend([notice, ""])
    lines.extend(["| 字段 | 记录值 | 来源 | 核对依据 |",
                  "| --- | --- | --- | --- |"])
    for row in rows:
        value = row["value"] if row["value"] is not None else "未知"
        lines.append("| " + " | ".join(_cell(item) for item in (row["label"], value, row["source_label"], row["evidence"])) + " |")
    if not any(row["path"].startswith("football_profile.attributes.") for row in rows):
        lines.append("| 可见足球属性 | 未知 | 未知 | — |")
    if player.get("portrait_evidence"):
        lines.extend(["", "随机人身份核对依据", "", str(player["portrait_evidence"])])
    lines.extend(["", "## 摄影与造型判断", "",
                  "以下是根据已有资料给摄影师的建议。未记录的外貌细节可在首次设计时自由选择。"])
    for style, title in (("studio", "定妆照"), ("match", "赛场近景")):
        lines.extend(["", f"### {title}", ""])
        portrayal = requests[style].get('portrayal', {})
        if portrayal:
            lines.extend(["人物表现：" + portrayal['text'], "", "转换依据：" + portrayal['basis'],
                          "", "方法版本：" + portrayal['version'], ""])
        lines.extend("- " + direction for direction in requests[style]["creative_direction"])
    return "\n".join(lines) + "\n"


def _attachments(player, requests):
    lines = ['# 本包要附哪些图片', '',
             '身份图只延续面孔；球衣图只参考衣服。已采用人像中的旧衣服不限制本次选款。', '']
    for style, label in (('studio', '第一张：定妆照'), ('match', '赛场近景')):
        brief = requests[style]
        lines.extend([f'## {label}', '', f"描述文件：{style}.txt。请求编号：{brief['id']}。", ''])
        for ref in brief['references']:
            purpose = _ATTACHMENTS[ref['purpose']][1]
            lines.append(f"- {ref['filename']}：{purpose}。")
        if not brief['references']:
            lines.append('无需附图，只提交描述全文。')
        kit = brief.get('kit_reference')
        if kit:
            lines.extend(['', f"球队：{kit['club']}；款式：{kit['label']}。",
                          '已确认服装说明：' + (kit.get('description') or '未记录，以所附球衣图为准。'),
                          '素材来源：' + kit['source']])
        elif any((player.get('kit_reference') or {}).values()):
            lines.extend(['', '未配置共享球衣，服装沿用人物资料中的既有说明。'])
        else:
            lines.extend(['', f"待补：{player.get('club') or '该球队'}的一张可确认款式的正面球衣图，或主辅色、领口、主要纹样说明。",
                          '本包暂用简洁素色球衣，不声称代表球队真实款式。'])
        if style == 'match' and brief['identity_mode'] == 'redesign':
            lines.extend(['', '这是备用重新设计描述，没有第一张照片的人脸参考。认可首张后，请另导出保留长相的赛场请求。'])
        lines.append('')
    return '\n'.join(lines)


def _readme(player, requests, notice):
    intro = notice + '\n\n' if notice else ''
    studio = requests['studio']
    match = requests['match']
    match_note = ('赛场描述已绑定已采用的人脸，请按 attachments.md 附 reference.png 和可用的 kit.png。'
                  if match['reference_id'] else 'match.txt 仅为备用重新设计描述，没有首张人脸参考；先不拿它生成第二张。')
    offline_note = ('本包能力来自同一存档的离线读取，解析器对该游戏构建未全面验证，本人的能力尚未逐项画面核验；'
                    '基本资料与外貌的具体来源见sources.md。此快照只用于新请求，未覆盖旧资料或旧包。'
                    if player.get('offline_source') else '本包采用当前项目登记资料，未知字段保持缺省。')
    return f"""# {player['name']}试拍包

{intro}存档：{player['save_context']}。人物 ID：{player['player_id']}。描述版本：{studio['prompt_version']}。

## 第一张怎么生成

1. 打开 studio.txt，复制全文给 ChatGPT 或选用的生图工具，先生成一张定妆照。
2. 按 attachments.md 附图：kit.png 只参考衣服；首次设计不附旧脸。若文件未列出图片，无需附图。
3. 查看年龄、肤色发型、面孔、完整头顶至上胸裁切，以及已有依据的球衣特征。首轮合计仍为 3～5 张。

## 怎么导回与认可

本包的定妆照和赛场照各有一个固定请求编号。重新准备描述会产生新编号。按实际使用的描述打开下方链接，即可回到对应的原请求。

正常退出游戏，等辅助组件关闭后，在 run.py 所在目录运行 `python -B -X utf8 run.py --dev`。如果开发后台已启动，可直接打开链接。

- [导入这次定妆照]({_request_link(studio)})（`{studio['id']}`）
- [导入这次赛场照]({_request_link(match)})（`{match['id']}`）

核对人物和请求编号后导入图片。完成后按 Ctrl+C 关闭开发后台，再进游戏，在对应球员的面板预览候选，满意后点“采用到游戏”。

## 第二张什么时候准备

{match_note}

认可并在项目中采用首张后，再导出「保留长相＋赛场近景」请求；它将附所选人脸 reference.png，并沿用届时选定的同队球衣。人脸图负责身份，球衣图负责服装，旧人像里的衣服不约束新款。不要只把第一张图随意附到旧的重新设计请求上。

备用赛场请求号：`{match['id']}`。它与当前定妆请求分别保存，不能混用导回编号。

## 包内材料和来源

- profile.json：本次实际使用的资料快照。
- sources.md：逐字段来源与简短转换依据。
- studio.txt / match.txt：可以复制的完整模型描述，不含原始能力数值或内部ID。
- attachments.md：附图文件名、各图用途、球衣依据及待补素材。
- requests.json：固定的请求和参考记录；供程序导回，模型不需要它。
- trial_log.json：回图后记录实际使用的产品/模型及选择理由，目前尚未出图。

{offline_note}

导出只准备资料与描述，不生成照片，也不替换游戏头像。游戏内采用仍须核对当前人物，并由玩家明确选择。
"""


def export_player_brief(store: Store, player_key: str, destination: Path | None = None, *, draft: bool = False,
                        player_snapshot: dict | None = None) -> Path:
    """Write a new bundle with two Store-backed requests, using one locked player snapshot."""
    if not isinstance(draft, bool):
        raise ValueError("draft 必须为布尔值。")
    with store.lock:
        player = store._player(player_key)
        if (player.get("source") not in ("game_read", "user_provided")
                or not all(str(player.get(field) or "").strip() for field in ("name", "game_version", "save_context", "player_id"))):
            raise ValueError("导出需要已经登记且姓名、版本、存档和 ID 齐全的真实球员。")
        confirmed = _confirmed_newgen(player)
        if not draft and not confirmed:
            raise ValueError("导出需要已确认的真实随机人，请先核对球员身份及依据。")
        notice = ""
        if draft:
            notice = ("**资料草稿。随机人资源标记与 r- 映射待实机确认。此包供先核对资料和试拍描述。**"
                      if not confirmed else "**资料草稿。已记录随机人资源标记与头像映射依据，请核对下列资料。**")
        bundle_id = ("draft-" if draft else "") + uuid4().hex
        target = (Path(destination) if destination is not None else
                  store.root / "player_briefs" / player_key / bundle_id).resolve()
        if target.exists():
            raise FileExistsError(f"导出目录已存在，请选择新目录：{target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".brief-", dir=target.parent) as stage:
            bundle = Path(stage) / "bundle"
            bundle.mkdir()
            match_mode = 'preserve' if store.data['accepted'].get(player_key) else 'redesign'
            requests = {style: store.prompt(player_key, style, identity_mode=match_mode if style == 'match' else 'redesign',
                                           provider_id="manual", model_id="manual", player_snapshot=player_snapshot)
                        for style in ("studio", "match")}
            profile = requests["studio"]["player_snapshot"]
            for name, obj in (("profile.json", profile), ("requests.json", requests)):
                (bundle / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            for style, request in requests.items():
                (bundle / (style + ".txt")).write_text(request["text"], encoding="utf-8")
                for reference in request['references']:
                    shutil.copyfile(store.root / reference['path'], bundle / reference['filename'])
            (bundle / 'attachments.md').write_text(_attachments(profile, requests), encoding='utf-8')
            trial_log = {'player_key': player_key, 'status': 'awaiting_images', 'total_image_budget': [3, 5], 'photos': [],
                         'entry_fields': {'request_id': '对应requests.json中的实际请求', 'candidate_id': '导回后填写',
                                          'reference_id': '无参考为null，有参考沿用请求记录', 'generation_product': '实际使用的产品',
                                          'generation_model': '产品未显示则留null，不猜测', 'selection_reason': '一句采用或重试理由'}}
            (bundle / 'trial_log.json').write_text(json.dumps(trial_log, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            (bundle / "sources.md").write_text(_source_table(profile, requests, notice), encoding="utf-8")
            (bundle / "README.md").write_text(_readme(profile, requests, notice), encoding="utf-8")
            bundle.rename(target)
        shutil.make_archive(str(target), 'zip', root_dir=target)
    return target
