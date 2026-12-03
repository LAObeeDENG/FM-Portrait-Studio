# 第三方代码与许可

本项目自有代码和文档采用 GPL-3.0-or-later，保留与 Football Manager、BepInEx 及其接口组合的附加许可。第三方依赖维持各自许可；展示素材的范围另作说明。[许可全文](../../LICENSE) · [适用范围与附加许可](LICENSING.md)

## RegenerateFM 源码归属

Copyright (C) 2026 Rob Macrae。原生插件改编了 RegenerateFM 的球员资料绑定、头像读取与刷新、PNG 编码等实现，肤色词表也参考了同一提交。上游采用 GPL-3.0-or-later，并在原始声明中写明与 Football Manager、BepInEx 及其接口组合的附加许可，以及修改版标识和名称使用条款。[上游固定提交](https://github.com/robdmac/RegenerateFM/tree/6a0a4f57d9acb30bb7fe3523ff54cd3e1c83af4b) · [原始署名与附加条款](../../src/native/Mymod.FM27/RegenerateFM-NOTICE.md) · [改编涉及的源码](../../src/native/Mymod.FM27/README.md)

## 运行和打包依赖

| 组件 | 用途 | 许可及安装包内的位置 |
| --- | --- | --- |
| Pillow 13.0.0 | 头像及参考图的读取和处理 | MIT-CMU，见后台包内 `python/packages/pillow-13.0.0.dist-info/licenses/LICENSE` |
| fmsave 0.14.9 | 离线读取 FM 存档 | MIT，见后台包内 `python/packages/fmsave-0.14.9.dist-info/licenses/LICENSE` |
| CPython 3.13.17 | Windows 便携后台 | 解释器及随附组件许可见后台包内 `python/LICENSE.txt` |
| backports.zstd 1.8.1 | 便携 Python 的 Zstandard 支持 | PSF-2.0，见后台包内 `python/packages/backports_zstd-1.8.1.dist-info/licenses/` 中的 `LICENSE.txt` 及 zstd 的 `LICENSE_zstd.txt` |
| BepInEx 6.0.0-be.760+a1afbfb 及宿主组件 | 加载原生插件 | BepInEx、UnityDoorstop 为 LGPL 2.1，Il2CppInterop 为 LGPL 3.0。安装包 `licenses/bepinex/` 中的 `README.md` 逐项列出组件，`notices/` 收录许可，`source/` 收录上述三项的对应源码，`SOURCES.sha256.txt` 记录固定来源及校验值 |

原生插件在构建时从本机游戏安装目录引用 FM、SI、Unity 接口程序集。源码仓库只保留工程引用。[原生工程](../../src/native/Mymod.FM27/Mymod.FM27.csproj)

后台包为发行目录中的 `payload/runtime.zip`，安装后解压至 `FM27 Portrait Test`。轻量封装仅省去Pillow可选的AVIF与FreeType编译扩展；原有许可、声明、包元数据及源码模块保留。宿主采用未改动的官方 `payload/host.zip`。
