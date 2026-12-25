<p align="center">
  <img src="site/assets/brand-mark.svg" width="72" height="72" alt="">
</p>

<h1 align="center">FM 球员影像室</h1>

<p align="center">FM Portrait Studio　/　FM27 随机人头像生成工具</p>

<p align="center">
  <a href="https://laobeedeng.github.io/FM-Portrait-Studio/"><img alt="项目网页" height="24" src="https://img.shields.io/badge/项目网页-7651B9?style=flat-square&amp;logo=data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0ibm9uZSIgc3Ryb2tlPSJ3aGl0ZSIgc3Ryb2tlLXdpZHRoPSIyIj48Y2lyY2xlIGN4PSIxMiIgY3k9IjEyIiByPSIxMCIvPjxlbGxpcHNlIGN4PSIxMiIgY3k9IjEyIiByeD0iNCIgcnk9IjEwIi8%2BPHBhdGggZD0iTTIgMTJoMjAiLz48L3N2Zz4%3D"></a>
  <a href="https://github.com/LAObeeDENG/FM-Portrait-Studio/releases/latest"><img alt="下载插件" height="24" src="https://img.shields.io/badge/下载插件-285F62?style=flat-square&amp;logo=data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0ibm9uZSIgc3Ryb2tlPSJ3aGl0ZSIgc3Ryb2tlLXdpZHRoPSIyIj48cGF0aCBkPSJNMTIgMnYxNG0tNi02IDYgNiA2LTZNMyAxNXY2aDE4di02Ii8%2BPC9zdmc%2B"></a>
  <a href="https://github.com/LAObeeDENG/FM-Portrait-Studio/issues"><img alt="问题反馈" height="24" src="https://img.shields.io/badge/问题反馈-474454?style=flat-square&amp;logo=github&amp;logoColor=white"></a>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a>　/　<a href="docs/GUIDE.md">使用指南</a>　/　<a href="docs/PROVIDERS.md">API 配置</a>
</p>

在随机人球员资料页生成或导入照片，预览后再决定要不要换上。

当前版本为 0.7.7。实测环境为 Windows x64、Steam 版 FM27（27.1.1、27.2.0 和 27.2.1）和本地存档。其他游戏版本和云存档尚未验证。

## 快速开始

请在 [Releases](https://github.com/LAObeeDENG/FM-Portrait-Studio/releases/latest) 下载完整安装包。源码 ZIP 仅供开发和编译。

### 安装

1. 拿到完整安装包 `FM-Portrait-Studio-0.7.7.zip` 后，保存进度并正常退出 FM。将整个安装包解压到一个文件夹，双击「安装头像工具.exe」。包内自带 Python 和 BepInEx。已有兼容的 BepInEx 时，安装器会复用它，保留其他补丁和公共配置。
2. 确认游戏目录，点「安装 / 更新」。如果安装器没找到游戏，点「浏览」，选择包含 `fm.exe` 的文件夹。
3. 从 Steam 启动 FM。首次安装自带加载器时会联网下载约 3 MB 的基础库，第一次启动 FM 可能比平时慢。载入本地生涯，新建生涯请先保存一次。

### 第一次使用

1. 在随机人球员资料页，点「操作」→「生成头像」，核对姓名和 ID，选好照片样式。菜单里没有这一项时，可用页头的「生成头像」按钮。
2. 在游戏内生成照片需要自己的 API Key。从「生成设置」打开 `providers.json`，在所选服务的 `api_key` 字段填入密钥并保存。选好服务商和模型，点「保存选择」。已有图片可跳过这一步。[图片服务配置](docs/PROVIDERS.md)
3. 点「准备描述」。确认描述后，点「生成照片」或「导入候选」。生成照片可能消耗账户额度。修改照片设置后，请重新准备描述。
4. 在候选区预览，满意后点「采用到游戏」。想换回原图时，点「恢复游戏原头像」并确认。候选照片和已认可的人脸都会保留。[照片的保存与恢复](docs/GUIDE.md#换头像与管理照片)

准备好描述后，也可以复制文字或导出参考图，在其他工具里做好照片再导入。准备描述、导入和采用都无需在影像室配置 API Key。

![随机人康纳·科利尔的球员资料页，操作菜单第一项为生成头像](site/assets/game-menu-071.jpg)

[头像面板](site/assets/game-panel-071.jpg) · [生成设置](site/assets/game-settings-071.jpg)

## 更新与卸载

更新时退出 FM，运行新版安装器，点「安装 / 更新」。识别到旧版后，安装器会保留 API Key、模型配置、照片和生涯资料。

卸载前请正常退出 FM，运行 `文档/Sports Interactive/FM27 Portrait Test/卸载头像工具.exe`。它已随安装保留，删除下载包后仍能使用。卸载默认备份照片、API Key 和历史记录，保留游戏存档和其他头像包。

## 问题反馈

如果面板一直在等待确认生涯，请在游戏的载入界面点「浏览」，重新选择该存档载入。其他问题可先查阅[常见问题](docs/GUIDE.md#遇到问题)。

在 [GitHub Issues](https://github.com/LAObeeDENG/FM-Portrait-Studio/issues) 反馈时，请附上游戏和插件版本、操作步骤以及屏幕上的错误文字。请勿发送 API Key、个人配置文件或游戏存档。

## 开发

C# 插件负责游戏内面板和头像刷新，Python 后台负责整理球员资料、生成描述、调用图片服务和管理候选照片。

[开发说明](docs/development/README.md) · [游戏接入](docs/development/CAREER_CONTEXT.md#游戏内接入) · [打包说明](docs/development/BUILD.md)

---

[GPL-3.0-or-later](LICENSE) · [许可说明](docs/development/LICENSING.md)
