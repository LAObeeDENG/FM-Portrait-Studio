# 本机接口与数据约定

原生插件通过只监听 `127.0.0.1` 的辅助服务通信。POST 正文为 JSON 对象，最大 23 MiB。图片字段使用 Base64，源文件上限 16 MiB，仅支持单帧 PNG、JPEG、WebP，每边最多 8192 像素、总计最多 2400 万像素。错误响应带 `error`。所有路由和人物校验以[HTTP 服务](../../src/mymod/server.py)及[原生桥](../../src/mymod/native_bridge.py)为准。

## 生涯与当前人物

下表路径相对 `/api/native/`。除明确列为 GET 的接口外，均使用 POST。

| 路径 | 输入与返回 |
| --- | --- |
| `career/begin`、`career/resolve`、`career/status` | 每轮载入绑定 `session_id, load_id`。begin 带游戏版本，resolve 带实际 `save_path, load_name`。status 返回识别状态及需要刷新的本项目人物目录；ready 才可绑定人物。 |
| `career/refresh-result`、`career/saved` | 前者回报本次切档资源刷新。后者携带当前生涯、父快照、实际保存路径和去重的 `save_id`。需要寻找轮换输出时，插件还能提供 `scan_rotations, output_length, output_written_ticks`。[身份与轮换规则](CAREER_CONTEXT.md) |
| `context` | 传入游戏版本、会话、载入编号、`view_id, name, player_id`，可附 `save_context, save_date, profile`。后台核对当前生涯，返回 `player_key, portrait_target_id, generation_catalog` 和已绑定身份。 |
| `release` | 带 `session_id, view_id` 释放单个面板；只带 session 结束整个会话。旧面板回包不能提交到另一个人。 |
| GET、POST `career-cleanup` | GET 返回待询问项目 `items[{career_id,label,candidate_count,bytes}]`；POST 带 `career_id, action`，action 取 `keep` 或 `delete`。确认时重新检查已知路径、在用生涯、任务和归属。[清理边界](../GUIDE.md#换头像与管理照片) |

人物操作均带 `view_id, player_key`。以下三个 GET 接口的查询串必须各提供这两个字段一次。

## 描述、服务与图片

| 路径 | 输入与效果 |
| --- | --- |
| GET `assets` | 返回本队本角色的 `kit_selection` 以及 `original_portrait`。缺项可为 null。只有同一人物本次可靠捕获的原 3D 才能在面板上勾选。 |
| `original-portrait`、`preview-kit`、`team-kit` | 原像提交当前人的 `resource_id, image_base64`。球衣预览接收 `images:[{filename,image_base64}]` 中的一张图；预览不保存。team-kit 的 `action=upload` 确认该图，`remove` 撤下手工款，重新采用游戏配色。[球衣归属与字段](CAREER_CONTEXT.md#球衣) |
| `prepare` | `style=studio\|match` 与 `identity_mode=redesign\|preserve` 独立，可加 `use_original_portrait, provider_id, model_id`。若传本次 `profile`，同时核对姓名、人物 ID 与存档。返回正式请求本身，含 `id, text, player_snapshot, references, kit_selection, portrayal` 等。准备成功不会提交 API、写入游戏或自动导出。 |
| `export` | 传当前人物的 `request_id`，返回 `export_directory`；只在显式导出时写正文、说明与本次实际附件。[导出保留规则](../GUIDE.md#换头像与管理照片) |
| `generate`、GET `generation`、`generation/resume`、`generation/stop` | generate 带 `request_id`，GET 查询该人的最近任务，resume/stop 带 `job_id`；统一返回 `{job: ...}`。同一请求重复点击不会再提交。任务锁定人物、参数、连接与附件，成功只增加候选；远端提交状态不明时不会自动重发。[任务与服务商](../PROVIDERS.md) |
| `import-file`、`import` | 文件选择器提交 `request_id, filename, image_base64`。后台核对请求归属，相同请求已存在的相同图片可复用。旧 import 支持已有请求的历史导入目录。返回人物候选列表、`imported_count, errors`。 |
| GET `portraits`、`delete-candidate` | 列表回传 `candidates, accepted_id, reference_url, applied_candidate_id, original_active, can_restore_original, application`。删除按 `candidate_id` 校验并回传新列表；已认可、当前应用/恢复所需、历史实际引用等候选受保护。 |
| `apply`、`restore`、`refresh-result` | 两个变更动作都复核 `name, player_id, save_context`；apply 还需 `candidate_id`。后台先备份并更新本项目映射。原生以本次 `operation_id, candidate_id, succeeded, message` 回报刷新；restore 的候选编号为 null。只有成功回执才显示已应用或原头像已启用，旧操作回执不能覆盖新结果。 |

每份请求保存独立人物与来源快照。逐字段依据在 `provenance.fields`，存档属性另标记 `attribute_source`。实际附件以 `references` 中的 `purpose, filename, path` 为准。用途分别为认可人脸 `identity`、原 3D `game_portrait`、服装 `kit`；旧字段 `reference_id/reference_url` 仅指认可人脸。[存档属性](CAREER_CONTEXT.md#读取存档) · [资料包](CONTRACTS.md#双样式资料包)

候选保留 `original.bin` 与 512×512 的 `portrait.png`。方图等比缩放，竖图保留全高、左右透明补边，横图居中裁成方形。预览和实际采用共用这一张头像。游戏恢复原像时仍保留项目认可脸供后续请求使用。[原图、备份与回收](../GUIDE.md#换头像与管理照片)

## 公共与开发接口

- GET `/api/health` 标识服务、进程、所属游戏进程、根目录和运行模式。GET `/api/providers` 返回可展示的模型目录与配置状态。私有连接、密钥和环境变量名均留在本机。[服务配置](../PROVIDERS.md) · [图像适配协议](#图片服务协议)
- `/api/providers` 与 `context.generation_catalog` 同源。模型 `capabilities` 是配置声明；`verified_capabilities` 是同服务ID/模型ID/协议/地址的成功回执汇总：无证据为 `{}`，文字成功为 `text_to_image: true`，带图成功列出 `reference_image_counts: [1, 2]`。数组是实际完成过的附件张数，不是支持上限，也不证明参考效果。只统计完成并得到可用候选的任务，不统计仅提交、远端完成但下载无效、失败或状态不明。
- GET `/images/<id>.png`、`/kit-images/<id>.png`、`/original-portraits/<id>.png` 分别返回预览、球衣和原 3D 图。路由只接受 32 位小写十六进制编号。
- `python src/run.py --dev` 额外开放网页、GET `/api/state`、GET `/api/environment` 与开发 POST。`/api/select` 选择辅助页的人物，`/api/players`、`/api/players/update` 管理人工人物；`/api/players/supplement` 给真实人物补充有来源的资料，不能改身份或伪造游戏读取证据。
- `/api/team-kit` 管理同队球衣，`/api/prompt` 准备请求，`/api/import` 导回当前请求的图片，`/api/accept` 只确认项目认可图。`/api/players/export-brief` 导出双样式资料包。写入游戏头像仍须原生人物上下文。

## 双样式资料包

开发时可从 `GET /api/state` 核对生涯、球员 ID 和 `player_key`，再运行 `python tools/scripts/export_player_brief.py "<player_key>"`。脚本通过 `POST /api/players/export-brief` 输出到 `src/local/player_briefs/<player_key>/`。用 `--port` 指定端口。离线使用 `--data-dir src/local` 前先退出后台，`--destination` 须为新目录。`--draft` 只导出待核实的草稿。

`studio.txt` 和 `match.txt` 各有独立请求，按 `attachments.md` 附图并通过包内 README 导回。要沿用新定妆照的长相，先认可这张照片，再准备赛场请求。人物资料和来源保存在 `profile.json`、`sources.md` 和 `requests.json`。[导出脚本](../../tools/scripts/export_player_brief.py)

## 图片服务协议

| 渠道与模型 | 项目默认参数 | 项目接受的参考图 |
| --- | --- | --- |
| ModelScope · `MiniMax/MiniMax-H3-Image` | `{"size":"1024x1024"}` | 最多 2 张。已实测一张认可人像用于保留长相的定妆照，双参考效果待验。 |
| ModelScope · `Qwen/Qwen-Image-2.1` | 新模板`{"size":"1024x1024"}` | 最多 2 张。模型页给出两张 `image_url` 的示例，本地图片按实际格式编码为 data URL。[托管模型页](https://modelscope.cn/models/Qwen/Qwen-Image-2.1)、[本地图片传入示例](https://www.modelscope.cn/docs/model-service/API-Inference/intro.md) |
| OpenAI · `gpt-image-2.6-flare` | `{"size":"1024x1024"}` | 最多 2 张。附图时使用图片编辑接口，单次请求固定 `n=1`。[图片生成指南](https://developers.openai.com/api/docs/guides/image-generation)、[模型页](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare) |

### 提交与取图

**ModelScope** 用 JSON 向 `/v1/images/generations` 提交模型与提示词，设置 `X-ModelScope-Async-Mode: true`。收到 `task_id` 后用 `GET /v1/tasks/{task_id}` 查询，并传 `X-ModelScope-Task-Type: image_generation`。成功时取第一张 `output_images`，任务返回 `FAILED` 时结束。

尺寸已接通官方通用`size`字段，格式为`宽x高`，如`1024x1024`或`1200x900`；不发送分开的`width/height/aspect_ratio`。官方表列Qwen-Image范围64×64至1664×1664，未列H3与Qwen 2.1的专属限制或整除要求。不能因模型示例没写size就断言不支持，也不把通用参数的发送验证写成两模型实际返回尺寸已验证。[托管推理参数表](https://www.modelscope.cn/docs/model-service/API-Inference/intro.md)

新配置模板请求1024×1024方图，最终512方形头像无需再裁边。两款魔搭模型已各有一次实际1024方图返回。要横向4:3可在对应模型`generation_defaults`设`{"size":"1200x900"}`，转方形仍需裁两侧各150像素；该规格只验证过参数发送，未真实出图。校验只约束格式和本工具解码范围，具体模型可能有更窄限制；尺寸被拒绝时直接报错，不自动换尺寸重发。实际宽高始终取返回原图。升级模板保留已有玩家配置。

本轮Qwen关闭面板后仍完成原任务；MiniMax从polling停止等待后到paused/download，再继续下载相同任务，未重新提交。完成后两目录只剩input.json与job.json，私有连接和冻结附件已清除。提交结果未知、改配置后续查、坏图重下等边界用本地模拟验证，不用实际API反复付费试错。

**OpenAI** 无附件时用 JSON 提交到 `/v1/images/generations`。带附件时向 `/v1/images/edits` 提交 multipart 表单，每张参考图一个 `image[]`，以实际文件内容决定 MIME。适配器支持 `size`、`quality`、`background`及静态`output_format`，从同步回执的 `data[0]` 取图。远端报错和返回体不直接展示给玩家。[官方图片生成与编辑指南](https://developers.openai.com/api/docs/guides/image-generation)

带认证的 API 请求禁止重定向。下载签名链接使用单独的无凭据客户端，每次重定向都检查目标地址。提交遇到断连、服务端错误或无有效回执时，适配器报告“提交结果未确认”。调用方应保留任务记录，避免重复提交和计费。
