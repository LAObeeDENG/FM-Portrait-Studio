# 图片 API 协议与验证范围

两种适配器都发送正式请求的完整提示词，按记录的用途和顺序附图。魔搭 MiniMax 文字生图和 Qwen 原 3D 单参考曾返回 760×1280 的竖图。显式请求 1024×1024 后，两款模型均返回过同尺寸的 PNG，可等比缩放为 512×512 头像。

| 渠道与模型 | 项目默认参数 | 项目接受的参考图 |
| --- | --- | --- |
| ModelScope · `MiniMax/MiniMax-H3-Image` | `{"size":"1024x1024"}` | 最多 2 张。已实测一张认可人像用于保留长相的定妆照，双参考效果待验。 |
| ModelScope · `Qwen/Qwen-Image-2.1` | 新模板`{"size":"1024x1024"}` | 最多 2 张。模型页给出两张 `image_url` 的示例，本地图片按实际格式编码为 data URL。[托管模型页](https://modelscope.cn/models/Qwen/Qwen-Image-2.1)、[本地图片传入示例](https://www.modelscope.cn/docs/model-service/API-Inference/intro.md) |
| OpenAI · `gpt-image-2.6-flare` | `{"size":"1024x1024"}` | 最多 2 张。附图时使用图片编辑接口，单次请求固定 `n=1`。[图片生成指南](https://developers.openai.com/api/docs/guides/image-generation)、[模型页](https://developers.openai.com/api/docs/models/gpt-image-2.6-flare) |

### MiniMax 参考图的渠道差别

MiniMax 直营 API 的 `POST /v1/images/edits` 明确支持 1～16 张参考图，JSON 传 `images` 数组，也支持 multipart。魔搭官方创空间同样提供上传参考图的网页体验。[MiniMax 官方编辑协议](https://platform.minimax.io/docs/api-reference/image-generation-h3-edits)、[魔搭官方创空间介绍](https://www.modelscope.cn/posts/421571)

项目使用魔搭的 `api-inference.modelscope.cn`。2026-12-02复核，其通用推理文档定义编辑模型的 `image_url` 数组，MiniMax专属示例只展示文字；模型元数据的支持标志与已成功的Qwen不一致，不能据此判断不支持。随后按用户授权完成一次真实单参考提交，证实MiniMax可沿用该通用附图协议。[魔搭通用参数](https://www.modelscope.cn/docs/model-service/API-Inference/intro.md) · [MiniMax托管示例](https://www.modelscope.cn/models/MiniMax/MiniMax-H3-Image)

适配器依据 `reference_images` 与 `max_reference_images` 决定是否附图，以有序的 Base64 `image_url` 发送。实测用一张认可人像作为身份参考，球衣使用文字描述，返回一张 1024×1024 RGB PNG。照片保留了脸部比例、发束和胡须轮廓，也沿用了参考照片的服装标识和构图。换衣与赛场姿态的效果仍待验证。

源码模板对 MiniMax、Qwen 和 OpenAI 均设为最多 2 张，使用同一套参考图规则。保留长相时可附认可人像和球衣，重新设计时可附原游戏 3D 头像和球衣。玩家若将容量改为 1 张，人像优先，衣服改用已确认的文字描述。MiniMax 双图提交已通过本地模拟，原 3D 真人化和双参考成图效果仍待实测。

## 透明背景（2026-12-02核对）

| 当前型号/渠道 | 官方依据与工程处理 |
| --- | --- |
| Qwen/Qwen-Image-2.1 · 魔搭 | 作者明确原生RGBA，并演示通过透明/alpha提示生成PNG。托管示例没有独立background字段及alpha保留承诺，因此发送代码原文、不添加猜测参数，实际托管回图仍待验证。[作者RGBA示例](https://github.com/QwenLM/Qwen-Image-2.1#transparent-image-generation-rgba) · [魔搭模型页](https://modelscope.cn/models/Qwen/Qwen-Image-2.1) |
| MiniMax/MiniMax-H3-Image · 魔搭 | 尚未找到官方原生透明输出承诺。用户实测反馈此次仍不透明，已按要求恢复浅灰定妆，不扩大为所有渠道均不支持。直营文档的PNG/JPEG/WebP选项不能证明alpha，且不能直接搬到魔搭。[直营文生图协议](https://platform.minimax.io/docs/api-reference/image-generation-h3-generations) · [魔搭模型页](https://www.modelscope.cn/models/MiniMax/MiniMax-H3-Image) |
| gpt-image-2.6-flare · OpenAI | 官方图片指南支持background=transparent，格式须为PNG/WebP。明确透明意图的历史v18请求仍发transparent/png；v19新定妆不自动添加。无图JSON与附图multipart均已模拟核验，本机实际API未调用。[官方输出设置](https://developers.openai.com/api/docs/guides/image-generation#customize-image-output) |

portrait-v18曾要求真实透明PNG、背景Alpha为0、自然边缘、不绘制棋盘格。用户实测后要求回退，当前v19恢复原浅灰背景，新定妆output_background为opaque，赛场为scene，旧请求不重写。魔搭目前只发送size；透明参数兼容保留，不自动抠图或重试另一个收费模型。

既有导入会保留源图Alpha，合成图验证背景0、半透明128和主体255均保留。实际效果须检查服务返回原图，不能以PNG扩展名、棋盘格画面或512缩放外补透明边作为成功证据。本次只查官方资料及隔离测试，没有新增生图。

## 提交与取图

**ModelScope** 用 JSON 向 `/v1/images/generations` 提交模型与提示词，设置 `X-ModelScope-Async-Mode: true`。收到 `task_id` 后用 `GET /v1/tasks/{task_id}` 查询，并传 `X-ModelScope-Task-Type: image_generation`。成功时取第一张 `output_images`，任务返回 `FAILED` 时结束。

尺寸已接通官方通用`size`字段，格式为`宽x高`，如`1024x1024`或`1200x900`；不发送分开的`width/height/aspect_ratio`。官方表列Qwen-Image范围64×64至1664×1664，未列H3与Qwen 2.1的专属限制或整除要求。不能因模型示例没写size就断言不支持，也不把通用参数的发送验证写成两模型实际返回尺寸已验证。[托管推理参数表](https://www.modelscope.cn/docs/model-service/API-Inference/intro.md)

新配置模板请求1024×1024方图，最终512方形头像无需再裁边。两款魔搭模型已各有一次实际1024方图返回。要横向4:3可在对应模型`generation_defaults`设`{"size":"1200x900"}`，转方形仍需裁两侧各150像素；该规格只验证过参数发送，未真实出图。校验只约束格式和本工具解码范围，具体模型可能有更窄限制；尺寸被拒绝时直接报错，不自动换尺寸重发。实际宽高始终取返回原图。升级模板保留已有玩家配置。

本轮Qwen关闭面板后仍完成原任务；MiniMax从polling停止等待后到paused/download，再继续下载相同任务，未重新提交。完成后两目录只剩input.json与job.json，私有连接和冻结附件已清除。提交结果未知、改配置后续查、坏图重下等边界用本地模拟验证，不用实际API反复付费试错。

**OpenAI** 无附件时用 JSON 提交到 `/v1/images/generations`。带附件时向 `/v1/images/edits` 提交 multipart 表单，每张参考图一个 `image[]`，以实际文件内容决定 MIME。适配器支持 `size`、`quality`、`background`及静态`output_format`，从同步回执的 `data[0]` 取图。远端报错和返回体不直接展示给玩家。[官方图片生成与编辑指南](https://developers.openai.com/api/docs/guides/image-generation)

带认证的 API 请求禁止重定向。下载签名链接使用单独的无凭据客户端，每次重定向都检查目标地址。提交遇到断连、服务端错误或无有效回执时，适配器报告“提交结果未确认”。调用方应保留任务记录，避免重复提交和计费。

## 五项离线模拟

1. ModelScope 文生图按原值发送1024方图尺寸，从提交到异步成功，跨来源下载和重定向时全程未发送 API Key。
2. Qwen两张本地图的顺序和MIME正确，1200x900与附图一并发送，能识别远端失败状态；MiniMax单图/双图通过同一通用协议模拟，配置开关控制是否附图。MiniMax真实验证范围仅为上文的一张认可人像。
3. OpenAI 无图走 JSON，带图走 multipart。两种调用保留原提示词并能解码 base64 返回图。
4. 区分明确拒绝和结果未确认，阻止 API 重定向与不安全的下载地址。
5. 按协议验证参数白名单，拒绝覆盖模型、提示词、认证、参考图或图片数量。

在项目根目录运行 `python -B -X utf8 -m unittest discover -s tests -p test_image_api.py -v` 即可复核。
