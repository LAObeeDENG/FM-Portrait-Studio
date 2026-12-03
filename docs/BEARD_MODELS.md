# FM27 男性肖像胡须造型

FM27 27.1.1.2511875 的男性新生人头像注册了 **10 款胡须资源**，包括无胡须、3 款胡茬和 6 款带独立毛束的造型。山羊胡和髭须的游戏长度都为 `Medium`，需要读取型号才能区分。`Goatee` 和 `None` 已通过实机人物确认，其余 8 款已核对游戏资源。

| 游戏长度 | 头像表序号和资源名 | 资源证据 |
| --- | --- | --- |
| None | 0 None | 专用空预制体，无渲染网格 |
| Stubble | 1 Stubble 3、2 Stubble 2、3 Stubble 1 | 三个不同材质将各自的胡茬纹理贴在同一脸部网格上 |
| Medium | 4 Goatee、6 Moustache | 两款分别有独立毛束网格，并带胡茬底层 |
| Long | 5 Beard、7 Beard_02、8 Beard_03、9 Beard_04 | 四个独立预制体。Beard 另含一层阴影网格 |

## 资源核对

`NewgenPlayer_Male_Portrait` 的 Initial 和 Update1 均指向 `PlayerPortraitRenderMale_HairRegistry`（pathID `-3143937297606347359`）。胡须取该表的 `m_facialHairs`。脚本从每项完整 GUID 打开预制体，记录 LOD1 渲染器实际引用的网格、材质和 `_BaseMap` 纹理。比赛模型另有自己的注册表。本机两表的十组序号、名称、长度和 GUID 相同。

在项目根目录运行 `python -B tools/scripts/review_beard_models.py --game-dir "<FM27 游戏目录>"` 可重建三视图。实体毛束按其网格、UV 和材质透明度绘制。胡茬层的纹理 alpha 恒为 255，图中显示蓝通道反相后的空间分布，可核对上唇、下巴、颊部和下颌的覆盖范围。该灰度诊断图省略了 FM 的皮肤着色、其他材质通道与灯光，实际颜色仍取当次人物记录。

## 运行时绑定

在 `NewgenPortraitRenderer.OnDressed` 中读取控制器实际选择的 `FacialHairIndex`。核实当前渲染数据源和控制器持有同一注册表，并确认 `FacialHairItem.Length` 等于此次肖像请求的 `NewgenAppearance.FacialHairStyle`。读取头发和胡须各自的索引，两项共享既有的缓存条目、完成回调和显示纹理核对。[原生读取](../src/native/Mymod.FM27/HairModelReader.cs)

球员页的 `newgen_<ID>`、人物缓存 ID 和画面纹理通过核对后，原生提交 `appearance.facial_hair_style=null`，并在字段来源中记录资源名、GUID、注册表、版本、索引和绑定证据。后台按已核实的资源解释中文造型，两种照片共用词表。未取得可靠型号时仍可使用独立读取的 `facial_hair` 和 `facial_hair_colour`。无胡须时只表达一次。[胡须中文词表](../src/mymod/beard_models.py)

## 实机验证

插件 0.5.11 在两名球员之间切换时，分别读到 Initial 表索引 4 的 `Goatee` 和索引 0 的 `None`。前者在定妆、赛场两种描述中都写出上唇窄弧、下唇小撮与下巴短须。后者仅写“无胡须”，没有沿用上一人的造型或须色。
