"""Build the standalone Windows FM27 recovery tool with its corresponding source."""

import os
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'src/native/Mymod.Installer'
RELEASE = ROOT / 'local/releases/FM27-Portraits-Recovery-20261203'
EXE = '安全停用头像工具.exe'


def main():
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    RELEASE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RELEASE) as temp:
        build = Path(temp)
        subprocess.run([str(compiler), '/nologo', '/codepage:65001', '/target:winexe', '/optimize+',
                        '/warnaserror+', '/main:Mymod.Installer.RecoveryForm',
                        '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
                        '/out:' + str(build / EXE), str(SOURCE / 'Installer.cs'),
                        str(SOURCE / 'Recovery.cs')], check=True)
        archive = build / (RELEASE.name + '.zip')
        with ZipFile(archive, 'w', ZIP_DEFLATED, compresslevel=9) as package:
            package.write(build / EXE, EXE)
            package.write(SOURCE / 'RECOVERY.md', '使用说明.md')
            package.write(SOURCE / 'COPYING', 'COPYING')
            for name in ('Installer.cs', 'Recovery.cs'):
                package.write(SOURCE / name, 'source/' + name)
        (build / EXE).replace(RELEASE / EXE)
        archive.replace(RELEASE.with_suffix('.zip'))


if __name__ == '__main__':
    main()
