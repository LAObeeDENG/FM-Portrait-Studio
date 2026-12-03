# 游戏内接入

已验证 Windows Steam FM27 **27.1.1.2511875** 和 BepInEx 6 IL2CPP **be.760**。0.7.1 在球员页的“操作”菜单加入“生成头像”。仅对已核对的页头 FrameActions 使用 IMenuContributor，首次成功加入后收起页头备用按钮。默认皮肤的 ReportHeader 位于顶层内容面板外，不能仅在该面板内查找。安装、使用和卸载见[使用指南](GUIDE.md)。开发者构建原生插件需本机对应版本的 interop 程序集和 .NET SDK，目标为 .NET 6。构建与部署分别运行 `tools/scripts/build_native.ps1`、`tools/scripts/deploy_native_plugin.ps1`；替换已部署 DLL 前须先正常退出 FM。[原生源码与 GPL 来源](../src/native/Mymod.FM27/README.md)

## 从人物页到照片

1. FM 载入本地生涯后，插件核对游戏提供的文件与载入事件，再让后台识别生涯。每次打开人物面板产生新的 `view_id`。后台把它绑定到当前生涯、人物 ID 与项目人物键，切档或释放后旧视图失效。[生涯识别](CAREER_CONTEXT.md)
2. `ProfileReader` 读取当前页的姓名、人物编号、位置和可见资料。新生人资源需能对应到当前资料区可见、唯一且对应本人的 `SI.UI.Image.m_imageAddressableID=newgen_<UID>`，据此确认 `r-<UID>` 映射。数据库数字 ID 本身不足以证明是新生人。发型、胡须和球衣按各自证据表解释，未读到的字段留空。[发型](HAIR_MODELS.md) · [胡须](BEARD_MODELS.md) · [球衣](TEAM_KITS.md)
3. 玩家选定妆或赛场，另选重新设计或保留长相。重新设计时可勾选本人的原 3D，原像纹理、缓存人物与资源 ID 必须对应。采图经 `GetPixels32` 和托管 `PortraitPng` 编码，原先使用 IL2CPP 重建的 `ImageConversion.EncodeToPNG` 曾造成游戏崩溃。保留长相采用当前认可的人像。球衣附件只指导衣服。[属性对照片的影响](ATTRIBUTE_CONVERSION.md)
4. 生成服务可用时可直接点“生成照片”。手动流程是准备描述、复制正文或导出素材，在外部出图后点“导入候选”。“上传球衣”和“导入候选”并排，前者预览草稿并确认后改变球队的服装参考，后者把图片归入本次人物请求。准备描述不会自动导出文件。生成设置、凭据和模型参考能力见[服务配置](PROVIDERS.md)。
5. 预览完整载入后才可采用。候选上的“保留长相时参考这张脸”标识当前认可人脸；游戏实际采用或恢复由另一次资源刷新回执确认。恢复游戏原头像会撤下本项目对此人的映射，保留候选与认可人脸。其他生涯的同号人物有独立记录。[应用接口](CONTRACTS.md) · [保留与删除](GUIDE.md#换头像与管理照片)

面板默认宽 744、高 704，主要操作固定在底部。描述区默认高 176，可独立滚动。三个值均可通过原生配置的 `[Panel]` 节调整。设置中服务商与模型列表浮在当前卡片上方，红色表示实际错误，橙色说明可处理的阻碍。

## 映射与刷新

Python 只在本工具名下的 `graphics/MymodPortraits/<目标ID>/` 写入人物图与单人映射，保存本次涉及的原配置、图片和恢复记录。目标为 `graphics/pictures/person/<目标ID>/portrait`。插件的 `GamePortraits` 重新扫描受影响的资源注册目录，核对扫描代数与目标索引后报告结果。磁盘写入成功和游戏实际刷新成功在后台分别记录。

FM 同版本多个生涯共用 graphics。切换时，后台仅将已核验的本项目人物包移出扫描范围或放回；空目录用于刷新旧索引。找不到所属生涯、已有未知映射或恢复有冲突时停止操作。后台不会接管第三方头像包。调查异常先区分当前视图、生涯、备份记录和 FM 刷新回执。[生涯与目录边界](CAREER_CONTEXT.md) · [原生读写链路](../src/native/Mymod.FM27/GamePortraits.cs)
