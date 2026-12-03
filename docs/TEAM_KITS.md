# 球队的门将与外场球衣

在球员资料页的“生成头像”面板中，可以为当前球队选择两种球衣来源。

1. **游戏内样式**：默认。读取球队球衣已解释的样式信息，直接写进服装提示词，不附衣图。未取得资料时明确提示并暂用素色。
2. **上传球衣参考**：指定 PNG/JPEG/WebP 正面图，可补充服装说明和来源；已有人工文字选款保持兼容。保存后覆盖游戏款，玩家可随时切回游戏内样式。

定妆与赛场自动使用同款。同一队的门将共用门将款，外场球员共用外场款，每类可单独上传一张。准备描述时按球员位置选择。模型只能接收一张人物参考时，球衣采用该款已有的文字说明，缺少说明则使用素色。

游戏内单次只选一张。先看缩略图，再点「保存球衣」；「取消更改」恢复原款。更换按相同流程，移除需确认后回到游戏配色。坏图、多图或取消不写选款；保存后旧描述失效，重新准备生图材料。PNG/JPG/WebP预览统一处理方向，待确认预览不落盘。

共享选款按**游戏版本、存档、球队显示名、球衣角色**关联。能识别门将位置时选 `keeper`，其余选 `outfield`。父队与青年队分别登记。当前读取主场款。

游戏配色来自当前球员球队的 `TeamReference`。外场读取 `KitHome`，门将读取 `KitHomeGK`。实机已核对外场款的底色、前景色和描边色。领口、条纹、颜色面积和徽标需要另有可靠参考。

## 参考图用途

| 模式 | 身份参考 | 球衣参考 |
| --- | --- | --- |
| 首次/重新设计 | 不附旧脸 | 可以附球衣 |
| 重新设计＋原3D参考 | 附本人游戏原3D图作造型参考 | 可以附球衣 |
| 保留长相 | 已采用的人像 | 本次球队选款 |

人脸图只保留五官与身份，旧图里的衣服不约束新款。球衣图只参考颜色、领口、肩部和纹样，不复制图中模特的脸。手动渠道支持两张附件。模型只支持一张图时，人脸优先；衣服退到已确认的文字，没有文字就用素色。新款不改旧请求。

青年队与一队的球衣分别登记。缺少该队的参考时，使用已确认的款式文字；仍无资料则使用素色。

## 存储与接口

- `team_kits` 保存已选的上传款，含 `game_version/save_context/club/role`。每队每个角色可选一款。历史记录缺少 `role` 时按外场款处理。
- `game_kits` 以同一组字段保存游戏款说明。原生传入 `profile.game_kit={club,role,description}`，逐字段依据保存在 `provenance.fields['game_kit.description']`。同角色的上传款优先。旧插件只提供外场款。
- 确认当前球队后，显式 `game_kit:null` 清除该队当前角色的游戏款，省略字段则保留已有记录。球队缺失，或读取球队与已保留的球员资料冲突时，跳过更新。新读数只影响新请求。
- 图片保存为 `local/team_kits/<id>.png`，保留整件衣服比例，最长边至多 2048，不按头像方式裁成正方形。换图写新文件，旧请求引用的图保留。
- `POST /api/team-kit`：`{player_key,source_mode?,label?,description?,source?,image_base64?,filename?,remove_image?}`。`source_mode=reference` 为默认兼容模式；不传新图则保留原图，`remove_image:true` 只移除图片。
- `source_mode=game` 解除该队当前角色的手工覆盖，旧图片文件继续供历史请求引用。之后生成采用对应角色的游戏款说明，没有读数则用素色。
- `GET /kit-images/<id>.png`：供本地页面预览。每个生成请求固定 `kit_selection`（原选款）和 `kit_reference`（该模型本次可用材料）。
- 原生接口：`/api/native/preview-kit`只预览；`/api/native/team-kit`按upload/remove保存或移除；`/api/native/assets`读取当前款。所有请求核对view_id/player_key，上传images数组必须恰好一张。完整字段见CONTRACTS。
- `references` 按 `identity`或`game_portrait`、`kit` 的顺序列 `{purpose,path,filename}`；两种人物参考互斥，`reference_id/reference_url` 继续只表示已采用人脸。旧请求不迁移。
- 导出包的 `attachments.md` 说明每张图用途；请求目录含 `prompt.txt/request.json/attachments.txt`、实际附件和 `incoming/`。所有手动/API结果仍走原候选、预览与采用流程。
