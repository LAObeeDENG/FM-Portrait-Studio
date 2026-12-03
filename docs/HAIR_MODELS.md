# FM27 原头像发型对照

本机 FM27 27.1.1.2511875 的男性新生人头像注册表有 **32 款**。独立核对了 31 个有发预制体的网格、材质和五视图，并确认了 1 个光头空预制体。 `hair-model-v2` 的 32 组资源名称、完整 GUID 与注册表逐项相等。定妆照和赛场照共用[中文词表](../src/mymod/hair_models.py)。

| 头像发型 | 实际注册的资源 | 已核实 / 总数 |
| --- | --- | --- |
| 光头 | Bald | 1 / 1 |
| 短发 | Short_02 至 Short_14 | 13 / 13 |
| 中等发长 | Medium_01 至 Medium_07 | 7 / 7 |
| 长发 | Long_01 至 Long_11 | 11 / 11 |

## 资源依据

游戏的 `NewgenPlayer_Male_Portrait` 路由到 `AppearanceDataSourcesAssets_PlayerPortraitRenderMale`。Initial 与 Update1 均引用 `PlayerPortraitRenderMale_HairRegistry`，pathID 为 `-3143937297606347359`。实际比赛渲染有独立的 `NewgenPlayerMale_HairRegistry`。其中 Short_02、Long_08、Long_09、Long_10、Long_11 的场上 GUID 各指向另一个预制体，这五个场上变体均排除在头像词表外。其他游戏版本、女性头像和新出现的 GUID 尚待另行核对。

开发时在项目根目录运行 `python tools/scripts/review_hair_models.py --game-dir "<FM27 游戏目录>"` 即可重建完整清单与五视图。脚本从注册表打开 GUID 对应的预制体，沿渲染器解析网格与材质的纹理，以固定比例呈现正面、斜前、侧面、背面和顶部。Short_02 使用能解析其卷发材质纹理的 LOD1，另外 30 个有发预制体使用 LOD2。光头按注册项、预制体名称与空网格确认。灰度视图只供判断外形和发束走向，最终发色取当次人物记录。[复核脚本](../tools/scripts/review_hair_models.py)

## 人物绑定与来源

游戏在人物资料页确认 `newgen_<人物ID>`、缓存条目、同人渲染回调及当前显示纹理。原生读取给出注册表、索引、模型名和 GUID。后台按模型名及完整 GUID 查询固定词条，把解释结果记作 `appearance.hair_style`、来源 `derived`。已绑定但未审核的型号仅采用已有发长、发色，并可撤下之前派生的造型。没有本人的有效观测时不作新判断。原始数据和映射版本存于本地，历史请求保留各自的原文。

0.5.5 在发型证据串中提供绑定信息，后台兼容其固定格式。自 0.5.6 起，原生提供结构化资源字段，后台统一解释中文词条。实机已确认部分型号，包括 `Medium_03`、`Short_13` 和 `Short_11`。

### 从型号到照片描述

实机读取 `Short_11` 时，当前人物的渲染回调和显示纹理相符，对应 Update1 注册表第 10 项。五视图可见顶部发束起伏、额前向前翘起、两侧较贴头。重新准备的定妆和赛场描述均包含这些特征，旧请求保留原文。
