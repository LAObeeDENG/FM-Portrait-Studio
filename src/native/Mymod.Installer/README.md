# FM27 球员影像室 · 安装与更新

1. 保存进度并正常退出 FM。完整解压安装包，双击“安装头像工具.exe”。
2. 确认安装器找到的 Steam 游戏目录。如果没找到，点“浏览”，选择包含 `fm.exe` 的文件夹。
3. 点“安装 / 更新”。安装器会自动运行 `Install.ps1`。已识别的旧版可以直接更新，照片和个人配置会保留。

安装完成后点“打开工具目录”，即可在 `文档/Sports Interactive/FM27 Portrait Test` 找到“卸载头像工具.exe”。删除下载包不影响卸载。影像室不注册为 Windows 应用，也不创建快捷方式。

## 构建

安装窗口使用 Windows 自带的 .NET Framework WinForms。在源码仓库根目录运行以下命令。若要输出到其他目录，请先创建目录，再修改 `/out:` 后的路径。

```powershell
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /target:winexe /platform:anycpu /optimize+ /debug- /codepage:65001 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll '/out:安装头像工具.exe' 'src\native\Mymod.Installer\Installer.cs'
```

本目录安装器源码按 GPL-3.0-or-later 提供，许可全文见 [COPYING](COPYING)。
