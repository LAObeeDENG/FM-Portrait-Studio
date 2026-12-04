# 项目许可

FM 球员影像室的项目自有源代码、构建与维护脚本、网页代码、原创 SVG 标志及文档，除另有说明外，采用 **GNU General Public License v3.0 or later（GPL-3.0-or-later）**。可以选择遵守 GNU GPL 第 3 版或自由软件基金会发布的后续版本。

许可全文见 [LICENSE](../../LICENSE)。文件中原有的作者、版权和来源声明继续保留。

## 与游戏组合的附加许可

本项目保留 RegenerateFM 针对 Football Manager、BepInEx 及其接口的附加许可；本项目许可人对其有权许可的新增代码也授予以下许可。它允许分发这种组合，不要求把游戏、加载器或相关库的源码纳入本项目的对应源码；这些组件仍遵守自身许可。

### Additional permission under GNU GPL version 3 section 7

If you modify FM 球员影像室, or any covered work, by linking or combining it
with Football Manager (or a modified version of it), the BepInEx framework,
the interop assemblies BepInEx generates from the game, or the libraries any
of these load, containing parts covered by the terms of their own licences,
the licensors of FM 球员影像室 grant you additional permission to convey
the resulting work. Corresponding Source for a non-source form of such a
combination need not include the source code of those parts.

## 署名与依赖

原生插件改编自 Rob Macrae 的 [RegenerateFM](https://github.com/robdmac/RegenerateFM/tree/6a0a4f57d9acb30bb7fe3523ff54cd3e1c83af4b)（Copyright © 2026 Rob Macrae），涉及球员资料绑定、菜单、头像读取与刷新、PNG 编码和肤色词表。FM 球员影像室是独立修改版。[原始署名、附加许可和名称条款](../../src/native/Mymod.FM27/RegenerateFM-NOTICE.md)

第三方组件沿用各自许可。安装包在 `source/` 提供源码和许可说明，后台依赖随 `payload/runtime.zip` 分发。

| 组件 | 用途 | 许可及安装包内的位置 |
| --- | --- | --- |
| Pillow 13.0.0 | 头像及参考图的读取和处理 | MIT-CMU，见后台包内 `python/packages/pillow-13.0.0.dist-info/licenses/LICENSE` |
| fmsave 0.14.9 | 离线读取 FM 存档 | MIT，见后台包内 `python/packages/fmsave-0.14.9.dist-info/licenses/LICENSE` |
| CPython 3.13.17 | Windows 便携后台 | 解释器及随附组件许可见后台包内 `python/LICENSE.txt` |
| backports.zstd 1.8.1 | 便携 Python 的 Zstandard 支持 | PSF-2.0，见后台包内 `python/packages/backports_zstd-1.8.1.dist-info/licenses/` 中的 `LICENSE.txt` 及 zstd 的 `LICENSE_zstd.txt` |
| BepInEx 6.0.0-be.760+a1afbfb 及宿主组件 | 加载原生插件 | BepInEx、UnityDoorstop 为 LGPL 2.1，Il2CppInterop 为 LGPL 3.0。安装包 `licenses/bepinex/` 中的 `README.md` 逐项列出组件，`notices/` 收录许可，`source/` 收录上述三项的对应源码，`SOURCES.sha256.txt` 记录固定来源及校验值 |

## 展示素材

`site/assets/` 中的游戏截图、游戏原头像及生成样片用于展示，不纳入上述自有代码的 GPL 授权范围；画面中的游戏界面、队徽和其他第三方素材不因收录而由本项目授予权利。原创 SVG 标志适用本页第一段的许可。

网页展示三个随机人的照片：凯文的Qwen对照图参考游戏原头像，MiniMax图由文字生成；康纳的Qwen定妆照通过产品API生成，赛场照由ChatGPT参考其认可人脸生成；马克的定妆照由ChatGPT按文字重新设计。后两张ChatGPT图片仅用于网页，未在游戏采用。游戏截图和原头像均来自本机FM27存档。

## 发布与修改

分发本项目或修改版时，保留适用的许可、署名和附加条款，并按 GPL 提供对应源码。完整安装包附带后台源码、原生与安装器源码及构建说明。单独分发组件时，应同时提供其适用许可与对应源码。
