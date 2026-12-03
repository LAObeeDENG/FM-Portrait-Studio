# BepInEx be.760 宿主及第三方许可

FM27 球员影像室安装包带有 Windows x64 的 BepInEx 6 Unity IL2CPP 运行文件。玩家由安装器安装宿主，以下材料供核对来源、查看许可和重新构建。

官方制品为 `BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.760+a1afbfb.zip`，34,324,795 字节。官方站流式下载与打包缓存的 SHA-256 均为 `9753b825578a3c3a31cc10067cd45a44a7bf56d3c34c4679e24d6adfd0fba8ea`。[固定制品](https://builds.bepinex.dev/projects/bepinex_be/760/BepInEx-Unity.IL2CPP-win-x64-6.0.0-be.760%2Ba1afbfb.zip) · [官方安装说明](https://docs.bepinex.dev/master/articles/user_guide/installation/unity_il2cpp.html)

## 许可与对应源码

| 宿主内的组件 | 随附的原始许可 / 源码 |
| --- | --- |
| BepInEx 核心、预加载器与 Unity 入口，be.760 | LGPL 2.1，[许可](https://raw.githubusercontent.com/BepInEx/BepInEx/a1afbfb169610ffbc1813d83e946c9e2cc0d2d63/LICENSE)、[对应源码](https://codeload.github.com/BepInEx/BepInEx/zip/a1afbfb169610ffbc1813d83e946c9e2cc0d2d63) |
| UnityDoorstop 4.5.0，游戏目录内的 winhttp.dll | LGPL 2.1，[许可](https://raw.githubusercontent.com/NeighTools/UnityDoorstop/33dab9a6733862eb81869ff08431d9478b28784b/LICENSE)、[对应源码](https://codeload.github.com/NeighTools/UnityDoorstop/zip/33dab9a6733862eb81869ff08431d9478b28784b) |
| Il2CppInterop 1.5.1-ci.829，Common、Generator、HarmonySupport 和 Runtime | LGPL 3.0，[许可及所引 GPL 3.0 全文](https://raw.githubusercontent.com/BepInEx/Il2CppInterop/6d9007c18cc8440830379c5e1d5714085e7ec577/LICENSE)、[对应源码](https://codeload.github.com/BepInEx/Il2CppInterop/zip/6d9007c18cc8440830379c5e1d5714085e7ec577) |
| BepInEx mini-coreclr 6.0.7，dotnet/ 下的 .NET 运行时 | [MIT 许可](https://raw.githubusercontent.com/BepInEx/dotnet-runtime/e10df436edd020835a630a40796ba48222acb1d5/LICENSE.TXT)、[此版本第三方声明](https://raw.githubusercontent.com/BepInEx/dotnet-runtime/e10df436edd020835a630a40796ba48222acb1d5/THIRD-PARTY-NOTICES.TXT)，来自 BepInEx/dotnet-runtime 6.0.7 |
| HarmonyX 与 Harmony | [HarmonyX](https://raw.githubusercontent.com/BepInEx/HarmonyX/97b2a2e9cecd6d0c757da4dbb696abaff9163faa/LICENSE)、[Harmony](https://raw.githubusercontent.com/BepInEx/HarmonyX/97b2a2e9cecd6d0c757da4dbb696abaff9163faa/LICENSE.Harmony) |
| MonoMod RuntimeDetour / Utils、Backports / ILHelpers | [RuntimeDetour / Utils](https://raw.githubusercontent.com/MonoMod/MonoMod/8fea48428622be858dd4f48b20ba1bf96ba09894/LICENSE)、[Backports / ILHelpers](https://raw.githubusercontent.com/MonoMod/MonoMod/a1b82852b2574742776af08818487b90b0bfab93/LICENSE) |
| Mono.Cecil、包括符号读写和 Microsoft.Cci.Pdb 的组件 | [Mono.Cecil](https://raw.githubusercontent.com/jbevain/cecil/04b44978799b4c5268955de2219cda45904aa397/LICENSE.txt)、[Microsoft.Cci.Pdb](https://raw.githubusercontent.com/jbevain/cecil/04b44978799b4c5268955de2219cda45904aa397/symbols/pdb/Microsoft.Cci.Pdb/LICENSE) |
| Cpp2IL、LibCpp2IL、WasmDisassembler、StableNameDotNet；Disarm | [Cpp2IL](https://raw.githubusercontent.com/SamboyCoding/Cpp2IL/558ddd98642010897d54316b51fbaa7889fda093/LICENSE)、[Disarm](https://raw.githubusercontent.com/SamboyCoding/Disarm/8574010015c8c56bb7faad7e407c50b0abe9cc72/LICENSE) |
| AsmResolver、AssetRipper.CIL、AssetRipper.Primitives、uTinyRipper | [AsmResolver](https://raw.githubusercontent.com/Washi1337/AsmResolver/124e161a9bc0ebb83b4d97276ae3da3c9cfe2fc5/LICENSE.md)、[CIL](https://raw.githubusercontent.com/AssetRipper/AssetRipper.CIL/06216e69825ccd6536dc17e9ca81c4d539ce9321/LICENSE)、[Primitives](https://raw.githubusercontent.com/AssetRipper/AssetRipper.Primitives/d759b3db98bf2a1cb8c2181faf5d405610aac585/License.md)、[uTinyRipper](https://raw.githubusercontent.com/AssetRipper/AssetRipper.Primitives/d759b3db98bf2a1cb8c2181faf5d405610aac585/Licenses/uTinyRipper.md) |
| Dobby 1.0.5、Iced | [Dobby 的 Apache 2.0 许可](https://raw.githubusercontent.com/BepInEx/Dobby/888d971214900374edbca6206fad6ded8a2c1311/LICENSE)、[Iced 许可](https://raw.githubusercontent.com/icedland/iced/601c40570d6c986c8e1a6a2e483dd2fdf5ade552/LICENSE.txt) |
| Gee.External.Capstone、Capstone 及 LLVM 派生部分 | [Capstone.NET](https://raw.githubusercontent.com/9ee1/Capstone.NET/b90e380c14e857865c94a355954236e678bd557c/LICENSE)、[Capstone](https://raw.githubusercontent.com/9ee1/Capstone.NET/b90e380c14e857865c94a355954236e678bd557c/Gee.External.Capstone/runtimes/LICENSE.TXT)、[LLVM 声明](https://raw.githubusercontent.com/capstone-engine/capstone/4.0.2/LICENSE_LLVM.TXT) |
| SemanticVersioning | [许可](https://raw.githubusercontent.com/adamreeve/semver.net/c52c9d4c5d34a6a3bb6ff45f7276d8b6e951a42d/LICENSE) |

三份源码压缩包保留官方提交内容和构建脚本。Il2CppInterop 源码内有上游随仓库提供的编译引用 `Il2CppInterop.Runtime/Libs/Il2Cppmscorlib.dll`，其工程标记为 `Private=false`。它仅在源码附件内，玩家本机的 FM 绑定由 BepInEx 首次启动时生成。表中链接指向固定的上游版本。安装包内的副本位于 `licenses/bepinex/notices/` 和 `licenses/bepinex/source/`，文件名、上游地址和 SHA-256 见[来源清单](SOURCES.sha256.txt)。

## 开发者重建

这些命令使用上游自己的工具链。源码压缩包内已有项目文件。需要从 Git 历史取得构建编号和更改日志的打包目标可在对应仓库检出表列提交后运行。正常安装和玩游戏均无需执行这些命令。

| 项目和提交 | 上游构建入口 |
| --- | --- |
| [BepInEx](https://github.com/BepInEx/BepInEx/tree/a1afbfb169610ffbc1813d83e946c9e2cc0d2d63) | 安装 .NET 8 SDK 和 Git，使用含历史和标签的检出，运行 `./build.ps1 --target MakeDist --build-type BleedingEdge --build-id 760`。构建程序在 `build/Program.cs`，固定 Doorstop 4.5.0、Dobby 1.0.5 及 mini-coreclr 6.0.7，输出位于 `bin/dist/`。 |
| [UnityDoorstop](https://github.com/NeighTools/UnityDoorstop/tree/33dab9a6733862eb81869ff08431d9478b28784b) | 在 Windows C/C++ 构建环境中运行 `./build.ps1 -Arch x64`，脚本取得所需的 Xmake。CI 将 `build/windows/x64/release/doorstop.dll` 作为 `winhttp.dll` 分发。 |
| [Il2CppInterop](https://github.com/BepInEx/Il2CppInterop/tree/6d9007c18cc8440830379c5e1d5714085e7ec577) | 使用 `global.json` 指定的 .NET 8 SDK，运行 `./build.ps1 --target=Pack --build_tag=ci.829`。构建步骤在 `build.cake` 中。 |

安装包采用固定的官方二进制。上述入口依照相同提交的构建脚本与 CI 记录整理，此次未重编第三方宿主。
