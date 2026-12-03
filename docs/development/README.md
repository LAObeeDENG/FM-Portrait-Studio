# 开发与构建

以下命令在 Windows 的仓库根目录运行。后台源码和原生插件在 `src/`，开发脚本和配置模板在 `tools/`。游戏接入已在 Steam 版 FM27 27.1.1.2511875 和 BepInEx be.760 上测试。

[游戏接入](../game/README.md) · [本机接口](CONTRACTS.md) · [生图协议](API_PROTOCOLS.md) · [打包](BUILD.md)

## Python 后台

使用 Python 3.13。需要读取本地存档属性时执行第二行。

```powershell
python -m pip install --target src/.vendor -r src/requirements.txt
python -m pip install --target src/local/tools/offline-reader -r src/requirements-offline.txt
python -B -X utf8 src/run.py --dev
```

打开 `http://127.0.0.1:8765`，按 Ctrl+C 停止。首次启动在 `src/local/` 创建示例资料和空凭据配置，不调用生图服务。与游戏后台同时运行时，用 `--data-dir` 指定独立数据目录，`--port 0` 选择空闲端口。

项目网页可用 `python -B -X utf8 tools/scripts/preview_site.py` 预览，地址为 `http://127.0.0.1:8840/`。在 GitHub Actions 手动运行「发布项目网页」，部署前会检查网页链接是否指向最新正式安装包。

## 游戏插件

插件目标为 .NET 6，已用 .NET 10 SDK 构建。脚本优先用 `local/tools/dotnet/dotnet.exe`，其次用 PATH 中的 `dotnet`。从本机 FM27 安装目录取得 BepInEx 的 `BepInEx/core` 和首次启动游戏后生成的 `BepInEx/interop`。

保存并退出 FM，按实际安装位置修改第一行。

```powershell
$env:FM_GAME_DIR = 'E:\SteamLibrary\steamapps\common\Football Manager 27'
.\tools\scripts\build_native.ps1
.\tools\scripts\deploy_native_plugin.ps1
```

也可给脚本传 `-GameDir`，直接用 dotnet 构建时传 `-p:GameDir=...`。在 `BepInEx/config/local.mymod.fm27.cfg` 的 `[Helper]` 下，将 `ProjectRoot` 指向仓库内 `src` 目录的绝对路径（其中包含 `run.py`），必要时将 `PythonExecutable` 设为解释器完整路径。

## 检查与提交

后台测试使用合成资料、临时目录和本机端口，无需 API Key 或启动游戏。按改动选择测试文件，省略文件名可运行全部后台测试。

```powershell
python -B -X utf8 tools/scripts/verify.py test_generation.py
python -B -X utf8 tools/scripts/verify.py test_generation_jobs.py
```

网页检查需 Node、Playwright 和 Edge。先运行 `python -B tools/scripts/verify.py --cards-only` 准备测试图，再运行 `node tools/scripts/verify_ui.cjs`。游戏面板需另行实测。

抽查本地存档时指定自己的文件，可重复传入 `--player-id`。外貌资源探针另需 UnityPy 和 `--game-dir`，输出仅留本地。

```powershell
python -B -X utf8 tools/scripts/probe_offline_save.py --save '<本地存档路径.fm>' --player-id 123456
```

旧自动导出的维护命令见 `python -B -X utf8 tools/scripts/cleanup_exports.py --help`。先预览范围，确认后关闭游戏和后台再执行 `--apply`；主动导出和玩家图片不在清理范围内。

提交前核对实际文件清单。凭据只提交空模板。个人配置、存档、私人照片、运行数据、游戏和 Unity/SI 程序集、interop、SDK、依赖缓存及构建产物均不入库。不要用 `git add -f` 绕过忽略规则。

[完整打包步骤](BUILD.md) · [GPL-3.0-or-later](../../LICENSE) · [许可范围与附加许可](../legal/LICENSING.md) · [第三方声明](../legal/THIRD_PARTY_NOTICES.md)
