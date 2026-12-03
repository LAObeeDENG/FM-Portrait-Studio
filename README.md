# FM 球员影像室

FM Portrait Studio · FM27 随机人头像生成工具

[项目网页](https://laobeedeng.github.io/FM-Portrait-Studio/) · [下载插件](https://github.com/LAObeeDENG/FM-Portrait-Studio/releases) · [安装使用](#快速开始) · [API 配置](docs/PROVIDERS.md) · [问题反馈](#问题反馈)

在随机人球员资料页生成或导入照片，预览后再决定要不要换上。

当前版本为 0.7.1。实测环境为 Windows x64、Steam 版 FM27（27.1.1.2511875）和本地存档。其他游戏版本和云存档尚未验证。

## 快速开始

玩家安装请使用完整安装包。仓库源码 ZIP 用于开发和编译。

### 安装

1. 拿到完整安装包 `FM-Portrait-Studio-0.7.1.zip` 后，保存进度并正常退出 FM。将整个安装包解压到一个文件夹，双击「安装头像工具.exe」。包内自带 Python 和 BepInEx。已有兼容的 BepInEx 时，安装器会复用它，保留其他补丁和公共配置。
2. 确认游戏目录，点「安装 / 更新」。如果安装器没找到游戏，点「浏览」，选择包含 `fm.exe` 的文件夹。
3. 从 Steam 启动 FM。首次启动需要联网准备组件，可能比平时慢。载入本地生涯，新建生涯请先保存一次。

### 第一次使用

1. 在随机人球员资料页，点「操作」→「生成头像」，核对姓名和 ID，选好照片样式。菜单里没有这一项时，可用页头的「生成头像」按钮。
2. 在游戏内生成照片需要自己的 API Key。从「生成设置」打开 `providers.json`，在所选服务的 `api_key` 字段填入密钥并保存。回到面板选好服务商和模型，保存设置后点「生成照片」。生成可能消耗该账户的额度。已有图片则直接点「导入候选」。[图片服务配置](docs/PROVIDERS.md)
3. 在候选区预览，满意后点「采用到游戏」。想换回原图时，点「恢复游戏原头像」并确认。候选照片和已认可的人脸都会保留。[照片的保存与恢复](docs/GUIDE.md#换头像与管理照片)

也可以点「准备描述」，复制文字或导出参考图，在其他工具里做好照片再导入。准备描述、导入和采用都无需在影像室配置 API Key。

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

[开发说明](docs/development/README.md) · [游戏接入](docs/game/README.md) · [打包说明](docs/development/BUILD.md)

## 许可

本项目采用 [GPL-3.0-or-later](LICENSE)。[许可范围与附加许可](docs/legal/LICENSING.md) · [第三方声明与致谢](docs/legal/THIRD_PARTY_NOTICES.md)
