# FM 球员影像室 · 卸载

1. 正常退出 FM，打开 `文档/Sports Interactive/FM27 Portrait Test`，双击“卸载头像工具.exe”。若工具或运行组件缺失，可直接运行完整安装包解压根目录中的卸载工具。
2. 确认游戏目录。若未自动找到，可在 Steam 游戏库中选择 FM 的“管理 → 浏览本地文件”，找到包含 `fm.exe` 的文件夹。
3. 选择是否保留个人资料，点“卸载影像室”并确认。

默认会把照片、设置、API Key、历史记录和自行添加的文件移到 `文档/Sports Interactive/FM27 Portrait Backup` 下的本次备份目录。卸载完成后，窗口会显示具体路径。

若勾选“同时删除影像室个人资料”，工具会删除已识别的候选照片、球衣、原图、密钥和任务历史。手动导出、无法识别的文件和修改过的程序文件仍会备份。

卸载会撤下影像室的头像映射，移除插件和后台，保留游戏存档、其他头像包、共享 BepInEx 和其他插件。已停用的影像室也可卸载。若提示后台仍在运行、文件被占用或头像资料不匹配，请保留现有资料，按窗口提示处理后重试。

如果改过 FM 用户目录，卸载前请接好以前存放头像的硬盘。卸载工具会检查默认目录和影像室记录过的自定义目录，只撤下有备份可核对的头像。跨盘归档时会先核对副本，再移除原文件。中途退出后可重新运行卸载工具。

如果加载器是影像室从 0.7.3 起单独安装的，卸载时会自动备份并停用它。已有其他插件、多个 Doorstop 启动文件、文件改动或无法确认归属时会保留加载器。若仍无法启动 FM，请按卸载结果中的提示操作。

## 重装后恢复资料

用完整包重新安装。仅在新安装尚未使用且 FM 已退出时，将备份中的 `FM27 Portrait Test/local` 复制回 `文档/Sports Interactive/FM27 Portrait Test`。**不要用旧备份覆盖已有新数据的目录。**

撤下的头像映射单独归档在与 `local` 同级的 `withdrawn-portraits`。若面板仍将原照片标为“已采用”，先点“恢复游戏原头像”，再预览并采用原候选。

## 构建与许可

本工具采用 GPL-3.0-or-later，许可原文见 `source/native/Mymod.Installer/COPYING`。包内附有源码、已知公开文件摘要和头像撤回脚本。在解压根目录运行以下命令可重新编译。

```powershell
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$dir = 'source\native\Mymod.Installer'
& $csc /nologo /target:winexe /platform:anycpu /optimize+ /codepage:65001 /main:Mymod.Installer.UninstallForm /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Web.Extensions.dll /reference:System.IO.Compression.dll /reference:System.IO.Compression.FileSystem.dll "/resource:$dir\KnownFiles.json,KnownFiles.json" '/resource:source\scripts\uninstall_portraits.py,UninstallPortraits.py' '/out:卸载头像工具.exe' "$dir\Installer.cs" "$dir\Uninstall.cs"
```
