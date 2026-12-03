# 外貌与球衣

[发型](#发型) · [胡须](#胡须) · [球衣](#球衣)

## 发型

本机 FM27 27.1.1.2511875 的男性新生人头像注册表有 **32 款**。独立核对了 31 个有发预制体的网格、材质和五视图，并确认了 1 个光头空预制体。 `hair-model-v2` 的 32 组资源名称、完整 GUID 与注册表逐项相等。定妆照和赛场照共用[中文词表](../../src/mymod/hair_models.py)。

| 头像发型 | 实际注册的资源 | 已核实 / 总数 |
| --- | --- | --- |
| 光头 | Bald | 1 / 1 |
| 短发 | Short_02 至 Short_14 | 13 / 13 |
| 中等发长 | Medium_01 至 Medium_07 | 7 / 7 |
| 长发 | Long_01 至 Long_11 | 11 / 11 |

### 资源依据

游戏的 `NewgenPlayer_Male_Portrait` 路由到 `AppearanceDataSourcesAssets_PlayerPortraitRenderMale`。Initial 与 Update1 均引用 `PlayerPortraitRenderMale_HairRegistry`，pathID 为 `-3143937297606347359`。实际比赛渲染有独立的 `NewgenPlayerMale_HairRegistry`。其中 Short_02、Long_08、Long_09、Long_10、Long_11 的场上 GUID 各指向另一个预制体，这五个场上变体均排除在头像词表外。其他游戏版本、女性头像和新出现的 GUID 尚待另行核对。

开发时在项目根目录运行 `python tools/scripts/review_hair_models.py --game-dir "<FM27 游戏目录>"` 即可重建完整清单与五视图。脚本从注册表打开 GUID 对应的预制体，沿渲染器解析网格与材质的纹理，以固定比例呈现正面、斜前、侧面、背面和顶部。Short_02 使用能解析其卷发材质纹理的 LOD1，另外 30 个有发预制体使用 LOD2。光头按注册项、预制体名称与空网格确认。灰度视图只供判断外形和发束走向，最终发色取当次人物记录。[复核脚本](../../tools/scripts/review_hair_models.py)

### 人物绑定与来源

游戏在人物资料页确认 `newgen_<人物ID>`、缓存条目、同人渲染回调及当前显示纹理。原生读取给出注册表、索引、模型名和 GUID。后台按模型名及完整 GUID 查询固定词条，把解释结果记作 `appearance.hair_style`、来源 `derived`。已绑定但未审核的型号仅采用已有发长、发色，并可撤下之前派生的造型。没有本人的有效观测时不作新判断。原始数据和映射版本存于本地，历史请求保留各自的原文。

0.5.5 在发型证据串中提供绑定信息，后台兼容其固定格式。自 0.5.6 起，原生提供结构化资源字段，后台统一解释中文词条。实机已确认部分型号，包括 `Medium_03`、`Short_13` 和 `Short_11`。

#### 从型号到照片描述

实机读取 `Short_11` 时，当前人物的渲染回调和显示纹理相符，对应 Update1 注册表第 10 项。五视图可见顶部发束起伏、额前向前翘起、两侧较贴头。重新准备的定妆和赛场描述均包含这些特征，旧请求保留原文。

## 胡须

FM27 27.1.1.2511875 的男性新生人头像注册了 **10 款胡须资源**，包括无胡须、3 款胡茬和 6 款带独立毛束的造型。山羊胡和髭须的游戏长度都为 `Medium`，需要读取型号才能区分。`Goatee` 和 `None` 已通过实机人物确认，其余 8 款已核对游戏资源。

| 游戏长度 | 头像表序号和资源名 | 资源证据 |
| --- | --- | --- |
| None | 0 None | 专用空预制体，无渲染网格 |
| Stubble | 1 Stubble 3、2 Stubble 2、3 Stubble 1 | 三个不同材质将各自的胡茬纹理贴在同一脸部网格上 |
| Medium | 4 Goatee、6 Moustache | 两款分别有独立毛束网格，并带胡茬底层 |
| Long | 5 Beard、7 Beard_02、8 Beard_03、9 Beard_04 | 四个独立预制体。Beard 另含一层阴影网格 |

### 资源核对

`NewgenPlayer_Male_Portrait` 的 Initial 和 Update1 均指向 `PlayerPortraitRenderMale_HairRegistry`（pathID `-3143937297606347359`）。胡须取该表的 `m_facialHairs`。脚本从每项完整 GUID 打开预制体，记录 LOD1 渲染器实际引用的网格、材质和 `_BaseMap` 纹理。比赛模型另有自己的注册表。本机两表的十组序号、名称、长度和 GUID 相同。

在项目根目录运行 `python -B tools/scripts/review_beard_models.py --game-dir "<FM27 游戏目录>"` 可重建三视图。实体毛束按其网格、UV 和材质透明度绘制。胡茬层的纹理 alpha 恒为 255，图中显示蓝通道反相后的空间分布，可核对上唇、下巴、颊部和下颌的覆盖范围。该灰度诊断图省略了 FM 的皮肤着色、其他材质通道与灯光，实际颜色仍取当次人物记录。

### 运行时绑定

在 `NewgenPortraitRenderer.OnDressed` 中读取控制器实际选择的 `FacialHairIndex`。核实当前渲染数据源和控制器持有同一注册表，并确认 `FacialHairItem.Length` 等于此次肖像请求的 `NewgenAppearance.FacialHairStyle`。读取头发和胡须各自的索引，两项共享既有的缓存条目、完成回调和显示纹理核对。[原生读取](../../src/native/Mymod.FM27/HairModelReader.cs)

球员页的 `newgen_<ID>`、人物缓存 ID 和画面纹理通过核对后，原生提交 `appearance.facial_hair_style=null`，并在字段来源中记录资源名、GUID、注册表、版本、索引和绑定证据。后台按已核实的资源解释中文造型，两种照片共用词表。未取得可靠型号时仍可使用独立读取的 `facial_hair` 和 `facial_hair_colour`。无胡须时只表达一次。[胡须中文词表](../../src/mymod/beard_models.py)

### 实机验证

插件 0.5.11 在两名球员之间切换时，分别读到 Initial 表索引 4 的 `Goatee` 和索引 0 的 `None`。前者在定妆、赛场两种描述中都写出上唇窄弧、下唇小撮与下巴短须。后者仅写“无胡须”，没有沿用上一人的造型或须色。

## 球衣

默认读取当前球队的主场款。外场取 `TeamReference.KitHome`，门将取 `KitHomeGK`。已核对底色、前景色和描边色。领口、条纹、颜色面积和徽标需要另外的依据。

上传一张 PNG、JPEG 或 WebP 正面图，预览后保存即可覆盖游戏款。取消、坏图或多图均保留原款。移除上传图后恢复游戏配色。定妆照和赛场照共用选款，青年队与一队分别登记。

### 参考图用途

| 模式 | 身份参考 | 球衣参考 |
| --- | --- | --- |
| 首次/重新设计 | 不附旧脸 | 可以附球衣 |
| 重新设计＋原3D参考 | 附本人游戏原3D图作造型参考 | 可以附球衣 |
| 保留长相 | 已采用的人像 | 本次球队选款 |

人脸图只保留五官与身份，旧图里的衣服不约束新款。球衣图只参考颜色、领口、肩部和纹样，不复制图中模特的脸。手动渠道支持两张附件。模型只支持一张图时，人脸优先；衣服退到已确认的文字，没有文字就用素色。新款不改旧请求。

### 存储与接口

- `team_kits` 保存已选的上传款，含 `game_version/save_context/club/role`。每队每个角色可选一款。历史记录缺少 `role` 时按外场款处理。
- `game_kits` 以同一组字段保存游戏款说明。原生传入 `profile.game_kit={club,role,description}`，逐字段依据保存在 `provenance.fields['game_kit.description']`。同角色的上传款优先。旧插件只提供外场款。
- 确认当前球队后，显式 `game_kit:null` 清除该队当前角色的游戏款，省略字段则保留已有记录。球队缺失，或读取球队与已保留的球员资料冲突时，跳过更新。新读数只影响新请求。
- 图片保存为 `local/team_kits/<id>.png`，保留整件衣服比例，最长边至多 2048，不按头像方式裁成正方形。换图写新文件，旧请求引用的图保留。
- `POST /api/team-kit`：`{player_key,source_mode?,label?,description?,source?,image_base64?,filename?,remove_image?}`。`source_mode=reference` 为默认兼容模式；不传新图则保留原图，`remove_image:true` 只移除图片。
- `source_mode=game` 解除该队当前角色的手工覆盖，旧图片文件继续供历史请求引用。之后生成采用对应角色的游戏款说明，没有读数则用素色。
- `GET /kit-images/<id>.png`：供本地页面预览。每个生成请求固定 `kit_selection`（原选款）和 `kit_reference`（该模型本次可用材料）。
- 原生接口：`/api/native/preview-kit`只预览；`/api/native/team-kit`按upload/remove保存或移除；`/api/native/assets`读取当前款。所有请求核对view_id/player_key，上传images数组必须恰好一张。详见[接口约定](../development/CONTRACTS.md)。
- `references` 按 `identity`或`game_portrait`、`kit` 的顺序列 `{purpose,path,filename}`；两种人物参考互斥，`reference_id/reference_url` 继续只表示已采用人脸。旧请求不迁移。
- 导出包的 `attachments.md` 说明每张图用途；请求目录含 `prompt.txt/request.json/attachments.txt`、实际附件和 `incoming/`。所有手动/API结果仍走原候选、预览与采用流程。
