"""Build the standalone uninstaller and the same tool embedded in the test release."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'src/native/Mymod.Installer'
EXE = '卸载头像工具.exe'
NAME = 'FM27-Portraits-Uninstall-0.7.2'


def build_uninstaller(work, runtime_files=None, plugin=None):
    """Snapshot the corresponding sources and public file inventory before compiling."""
    work.mkdir(parents=True, exist_ok=True)
    known = json.loads((SOURCE / 'KnownFiles.json').read_text('utf-8'))
    for relative, path in (runtime_files or {}).items():
        if relative.startswith('runtime/'):
            values = known['runtime'].setdefault(relative[8:], [])
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest not in values:
                values.append(digest)
    if plugin:
        digest = hashlib.sha256(plugin.read_bytes()).hexdigest()
        if digest not in known['plugins']:
            known['plugins'].append(digest)
    inventory = work / 'KnownFiles.json'
    inventory.write_text(json.dumps(known, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    files = {'source/native/Mymod.Installer/KnownFiles.json': inventory}
    for name in ('Installer.cs', 'Uninstall.cs', 'UNINSTALL.md', 'COPYING'):
        target = work / name
        shutil.copyfile(SOURCE / name, target)
        files['source/native/Mymod.Installer/' + name] = target
    script = work / 'uninstall_portraits.py'
    shutil.copyfile(Path(__file__).with_name('uninstall_portraits.py'), script)
    files['source/scripts/uninstall_portraits.py'] = script
    files['source/scripts/package_uninstaller.py'] = Path(__file__)
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    target = work / EXE
    subprocess.run([str(compiler), '/nologo', '/target:winexe', '/platform:anycpu', '/codepage:65001',
                    '/optimize+', '/warnaserror+', '/main:Mymod.Installer.UninstallForm',
                    '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll',
                    '/reference:System.Web.Extensions.dll', '/reference:System.IO.Compression.dll',
                    '/reference:System.IO.Compression.FileSystem.dll', '/resource:' + str(inventory) + ',KnownFiles.json',
                    '/resource:' + str(script) + ',UninstallPortraits.py', '/out:' + str(target),
                    str(work / 'Installer.cs'), str(work / 'Uninstall.cs')], check=True)
    files[EXE] = target
    return files


def package(output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output_dir) as temporary:
        work = Path(temporary)
        files = build_uninstaller(work / 'build')
        files['使用说明.md'] = files['source/native/Mymod.Installer/UNINSTALL.md']
        archive = work / (NAME + '.zip')
        with ZipFile(archive, 'w', ZIP_DEFLATED) as output:
            for name, path in sorted(files.items()):
                output.write(path, name)
        archive.replace(output_dir / archive.name)
        # A directly runnable copy is useful to players who already installed test2.
        files[EXE].replace(output_dir / EXE)
    return output_dir / (NAME + '.zip')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'local/releases')
    args = parser.parse_args()
    print(package(args.output_dir.resolve()))
