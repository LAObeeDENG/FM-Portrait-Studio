# 安装包构建与重编译

玩家直接使用安装窗口，不需要编译。本文件在仓库中为 `docs/development/BUILD.md`，随包提供的副本为 `source/BUILD.md`。

项目自有代码和文档采用 GPL-3.0-or-later。当前打包脚本把仓库中的 `LICENSE`、`docs/legal/LICENSING.md` 同时放入 `source/` 和后台运行目录；原生及第三方原有许可继续保留。

## 从源码仓库制作完整包

本节在 Windows 上的完整仓库根目录操作。准备 Python 3.13、.NET SDK（已用 .NET 10 构建）、Windows .NET Framework 4.x 编译器和已生成 BepInEx 接口的 FM27 本地安装。打包脚本优先使用 `local/tools/dotnet/dotnet.exe`，找不到时从 PATH 查找 `dotnet`。

1. 先按 `docs/development/README.md` 运行一次原生构建。首次构建可能需要联网获取 .NET 6 引用包并填充 `local/tools/nuget/`。正式打包使用同一缓存，关闭在线 NuGet 源。此处无需运行部署脚本。

   ```powershell
   $env:FM_GAME_DIR = 'E:\SteamLibrary\steamapps\common\Football Manager 27'
   .\tools\scripts\build_native.ps1
   ```

2. 首次运行 `python -B tools/scripts/prepare_portable_runtime.py`，按固定来源下载并校验便携 Python 和依赖。已准备好 `local/tools/portable-python-3.13.17/python/` 时跳过这一步。
3. 按 `docs/legal/bepinex/README.md` 下载官方 be.760 Windows x64 归档，原样保存为 `local/tools/BepInEx-be760.zip`。按同目录 `SOURCES.sha256.txt` 的第三列下载各文件，以第二列为相对路径存入 `local/toolstage/bepinex-760-legal/`，保留 `notices/` 和 `source/` 目录。已有完整 0.7.0 包时，也可直接复制包内的 `payload/host.zip` 到上述归档位置，并从 `licenses/bepinex/` 复制这两个目录。打包时会核对宿主归档及清单中每个文件的 SHA-256。
4. 确认前面各步成功后执行打包。下面示例使用单独的输出目录，避免覆盖现有交付包。成功后脚本还会更新仓库内的 `src/native/Mymod.Installer/KnownFiles.json`，提交前请核对新增的程序摘要。

   ```powershell
   python -B tools/scripts/package_test_release.py --game-dir "$env:FM_GAME_DIR" --output-dir local/build-review
   ```

## 从解压包重编译各组件

以下命令在完整解压后的安装包根目录运行。原生插件 README 引用的四篇说明随包放在 `source/docs/`。这些说明内的其他相对链接按完整源码仓库布局编写，查阅扩展资料和开发脚本时请使用完整仓库。

### 游戏插件

`source/native/Mymod.FM27/` 是 `plugin/Mymod.FM27.dll` 的对应源码。安装 .NET SDK，指定自己安装的 FM27（已由兼容 BepInEx 生成接口），执行：

```powershell
dotnet build .\source\native\Mymod.FM27\Mymod.FM27.csproj -c Release '-p:GameDir=E:\SteamLibrary\steamapps\common\Football Manager 27' -p:DebugType=None -p:DebugSymbols=false
```

产物位于该源码目录的 `bin/Release/net6.0/`。游戏程序集只作为本机构建引用，不随本包分发。

### 安装、停用工具与后台

安装窗口和安全停用工具共用 Steam 游戏目录识别代码，可用 Windows .NET Framework 编译器分别构建。

```powershell
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$shared = '/nologo','/target:winexe','/platform:anycpu','/codepage:65001','/optimize+','/warnaserror+','/reference:System.Windows.Forms.dll','/reference:System.Drawing.dll'
$installer = '.\source\native\Mymod.Installer\Installer.cs'
& $compiler @shared '/out:安装头像工具.exe' $installer
& $compiler @shared /main:Mymod.Installer.RecoveryForm '/out:安全停用头像工具.exe' $installer '.\source\native\Mymod.Installer\Recovery.cs'
& $compiler @shared /main:Mymod.Installer.UninstallForm /reference:System.Web.Extensions.dll /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll '/resource:source\native\Mymod.Installer\KnownFiles.json,KnownFiles.json' '/resource:source\scripts\uninstall_portraits.py,UninstallPortraits.py' '/out:卸载头像工具.exe' $installer '.\source\native\Mymod.Installer\Uninstall.cs'
```

`Install.ps1` 负责核对完整包并选择安装或更新，`Update.ps1` 负责已知测试版的差量替换、原程序备份和中断恢复。两份脚本均以 UTF-8 BOM 封装并纳入清单。`payload/runtime.zip` 内的 `mymod/` 和 `run.py` 是后台源码，无额外编译步骤。开发者可将此内包解压至工作目录查看源码；玩家无需手动解压。`payload/host.zip` 保留官方固定宿主包。安装器从两份压缩包按清单直接安装，避免另建完整临时副本。`source/scripts/` 保留从开发仓库制作安装包和便携 Python 的脚本；它们按开发仓库目录布局运行，并非在解压包中直接重新打包的入口。

卸载器内嵌对应的 `KnownFiles.json` 和头像撤下脚本，更新脚本也使用这份清单。清单只记录已知程序文件的路径与摘要，不含个人资料；完整打包时会并入当次后台和插件版本，并在成功出包后回存开发仓库，供下一版识别旧程序。`package_uninstaller.py` 可在开发仓库单独制作卸载小包。

同一卸载EXE同时放在完整包根目录与 `runtime/` 内，安装/更新后可直接从本机运行；不注册应用列表或快捷方式。卸载时从安装位置启动会先建立临时工作副本，原进程退出后再显示窗口，结束后清理临时副本，避免自身文件锁阻挡卸载。当前EXE不能嵌入自身摘要：本包更新器合入已核验manifest里的当前摘要，出包成功后再把EXE摘要记入开发仓库历史；包内KnownFiles仍是编译时嵌入的对应资源。独立小包仅作维护备用。

更新只处理标准安装目录，保留整个 `local/`、游戏存档、头像映射、共享加载器及其他插件。更新记录位于“文档/Sports Interactive/.fm27-portrait-update.json”，只含已知程序的事务信息；程序备份位于同级 `FM27 Portrait Backup/update-*`。卸载器遇到未完成更新会提示先重新运行安装器，避免两条恢复流程冲突。

修改发行内容后需通过打包脚本重新生成 `FILES.sha256`。每行是SHA-256、两个空格与相对路径，既包括外层真实文件及两份压缩包，也包括 `runtime/`、`host/` 前缀表示的待安装成员。清单中的运行成员与压缩包内路径对应，由安装器核对后直接写入。保留对应源码、许可与第三方声明；来源见同目录 `THIRD_PARTY_NOTICES.md` 和根目录 `licenses/`。
