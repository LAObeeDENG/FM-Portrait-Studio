# FM 球员影像室 · 安全停用

1. 正常退出 FM，运行解压包中的“安全停用头像工具.exe”。
2. 确认游戏目录包含 `fm.exe`，点“停用头像插件”。找不到目录时，可在 Steam 游戏库中选择 FM 的“管理 → 浏览本地文件”。
3. 从 Steam 启动游戏，载入原存档检查，暂时不要覆盖保存。
4. 若仍闪退，再退出 FM，点“仍闪退：停用加载器”。确认后会暂停**全部 BepInEx 插件**。从 Steam 重启游戏，再次载入存档检查。

停用头像插件时，工具先备份已有的 `BepInEx/LogOutput.log`，再移出头像插件 DLL，保留存档、照片、设置和其他插件。点“打开恢复目录”可在游戏目录的 `FM27-Portraits-Recovery` 中查看每次操作的备份和文件原路径。日志只留在本机。若文件被占用，请关闭占用程序后重试。

工具识别 BepInEx be.760、be.793 和 be.794 随附的 x64 Doorstop。若无法确认 `winhttp.dll`、BepInEx 6 IL2CPP 入口或加载开关，工具会保留原配置。确认停用后，工具先将 `doorstop_config.ini` 备份到本次恢复目录，再将 `[General]` 下的 `enabled` 改为 `false`。

要恢复共享加载器，请退出 FM，确认要重新启用其他 BepInEx 插件，然后在支持恢复的工具中勾选“如果加载器已停用，同时恢复全部 BepInEx 插件”。

## 构建与许可

本工具采用 GPL-3.0-or-later，许可原文见 `COPYING`。以下命令在独立停用工具的解压根目录运行。使用完整安装包时，源码和许可位于 `source/native/Mymod.Installer/`，请相应调整两个源码路径。

```powershell
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /codepage:65001 /target:winexe /optimize+ /main:Mymod.Installer.RecoveryForm /reference:System.Windows.Forms.dll /reference:System.Drawing.dll "/out:安全停用头像工具.exe" source\Installer.cs source\Recovery.cs
```
