"""Build the friends' self-contained Windows installer from explicit public inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from package_uninstaller import build_uninstaller


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'src'
SCRIPTS = ROOT / 'tools/scripts'
VERSION = '0.7.6'
NATIVE = SRC / 'native/Mymod.FM27'
INSTALLER = SRC / 'native/Mymod.Installer'
PORTABLE = ROOT / 'local/tools/portable-python-3.13.17/python'
HOST_ARCHIVE = ROOT / 'local/tools/BepInEx-be760.zip'
HOST_SHA256 = '9753b825578a3c3a31cc10067cd45a44a7bf56d3c34c4679e24d6adfd0fba8ea'
HOST_LEGAL = ROOT / 'local/toolstage/bepinex-760-legal'
HOST_DOCS = ROOT / 'tools/bepinex'
PACKAGE_DOCS = {
    'DEVELOPMENT.md': 'development/README.md',
    'PROVIDERS.md': 'PROVIDERS.md',
    'CAREER_CONTEXT.md': 'development/CAREER_CONTEXT.md',
    'CONTRACTS.md': 'development/CONTRACTS.md',
}
# The product accepts PNG/JPEG/WebP and does not render text into images.
UNUSED_IMAGE_EXTENSIONS = frozenset({
    'packages/PIL/_avif.cp313-win_amd64.pyd',
    'packages/PIL/_imagingft.cp313-win_amd64.pyd',
})
CS = '''AppearanceReader AppearanceValues CareerCleanupPrompt CareerLoad CareerSave GameKitReader
GamePortraits HairModelReader NativeClient NativeClient.Generation NativeHelper OriginalPortrait PortraitCallback
Panel PersonFlagReader PlayerId PlayerTeamReader TeamContext Plugin Plugin.Career Plugin.Cleanup Plugin.Generation Plugin.Materials PlayerPage PortraitMenu PortraitPng ProfileReader
PortraitPaths WindowsImagePicker'''.split()
MODULES = '''__init__ beard_models brief_export career_cleanup career_portraits career_runtime careers fm
generation generation_jobs hair_models helper_runtime image_api kits locking models native_bridge portrayal
portrayal_catalog profile_data provider_config providers saved_attributes server store'''.split()


def find_dotnet(tools):
    local = tools / 'dotnet/dotnet.exe'
    if local.is_file():
        return str(local)
    system = shutil.which('dotnet')
    if not system:
        raise FileNotFoundError('Install the .NET SDK or provide local/tools/dotnet/dotnet.exe.')
    return system


def host_legal_files():
    manifest = HOST_DOCS / 'SOURCES.sha256.txt'
    files = {'licenses/bepinex/README.md': HOST_DOCS / 'README.md',
             'licenses/bepinex/SOURCES.sha256.txt': manifest}
    rows = manifest.read_text('utf-8').splitlines()[1:]
    if len(rows) != 26:
        raise ValueError('Expected 23 notices and 3 source archives for BepInEx be.760.')
    for row in rows:
        digest, name, _ = row.split('  ')
        target = 'licenses/bepinex/' + name
        if not name.startswith(('notices/', 'source/')) or '..' in Path(name).parts or target in files:
            raise ValueError(f'Invalid BepInEx dependency entry: {name}')
        path = HOST_LEGAL / name
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError(f'BepInEx license or source checksum mismatch: {name}')
        files[target] = path
    return files


def package(game_dir, output_dir, prototype=False):
    release_name = f"FM-Portrait-Studio-{VERSION}" + ('-PROTOTYPE' if prototype else '')
    files = {'Install.ps1': SCRIPTS / 'install_test_release.ps1',
             'Update.ps1': SCRIPTS / 'update_test_release.ps1', 'README.md': ROOT / 'docs/GUIDE.md',
             'source/LICENSE': ROOT / 'LICENSE', 'runtime/LICENSE': ROOT / 'LICENSE',
             'source/BUILD.md': ROOT / 'docs/development/BUILD.md',
             'runtime/run.py': SRC / 'run.py', 'runtime/requirements.txt': SRC / 'requirements.txt',
             'runtime/requirements-offline.txt': SRC / 'requirements-offline.txt'}
    for name in ('providers.example.json', 'player_examples.json'):
        files['runtime/examples/' + name] = ROOT / 'tools/examples' / name
    for name in MODULES:
        files[f'runtime/mymod/{name}.py'] = SRC / 'mymod' / (name + '.py')
    if not (PORTABLE / 'pythonw.exe').is_file():
        raise ValueError('Run tools/scripts/prepare_portable_runtime.py before packaging.')
    for path in PORTABLE.rglob('*'):
        if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
            relative = path.relative_to(PORTABLE).as_posix()
            if relative not in UNUSED_IMAGE_EXTENSIONS:
                files['runtime/python/' + relative] = path
    files.update(host_legal_files())
    for name, source in PACKAGE_DOCS.items():
        files['source/docs/' + name] = ROOT / 'docs' / source
    for name in ('COPYING', 'README.md', 'RECOVERY.md'):
        files['source/native/Mymod.Installer/' + name] = INSTALLER / name
    files['source/scripts/package_test_release.py'] = Path(__file__)
    files['source/scripts/prepare_portable_runtime.py'] = SCRIPTS / 'prepare_portable_runtime.py'
    sources = [n + '.cs' for n in CS]
    if set(sources) != {p.name for p in NATIVE.glob('*.cs')}:
        raise ValueError('Review the native source allowlist before packaging the new build.')
    for name in [*sources, 'Mymod.FM27.csproj', 'COPYING', 'RegenerateFM-NOTICE.md', 'README.md']:
        files['source/native/Mymod.FM27/' + name] = NATIVE / name
    if any(p.get('api_key') or p.get('api_key_env') for p in
           json.loads(files['runtime/examples/providers.example.json'].read_text('utf-8'))['providers']):
        raise ValueError('The public provider template must have empty credentials.')
    if not (game_dir / 'BepInEx/interop/FM.UI.dll').is_file():
        raise ValueError('Supply the local FM27 game directory with generated BepInEx interop.')

    output_dir.mkdir(parents=True, exist_ok=True)
    tools = ROOT / 'local/tools'
    with tempfile.TemporaryDirectory(dir=output_dir) as tmp:
        work = Path(tmp)
        licensing = work / 'LICENSING.md'
        text = (ROOT / 'docs/development/LICENSING.md').read_text('utf-8')
        licensing.write_text(text.replace('(../../LICENSE)', '(LICENSE)').replace('(../../src/native/', '(native/'), 'utf-8')
        files['source/LICENSING.md'] = files['runtime/LICENSING.md'] = licensing
        readme = 'source/native/Mymod.FM27/README.md'
        text = files[readme].read_text('utf-8')
        for name, source in PACKAGE_DOCS.items():
            text = text.replace('../../../docs/' + source, '../../docs/' + name)
        files[readme] = work / 'native-readme.md'
        files[readme].write_text(text, 'utf-8')
        build = work / 'build'
        build.mkdir()
        with HOST_ARCHIVE.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != HOST_SHA256:
                raise ValueError('The official BepInEx archive does not match the pinned build.')
        digests = {}
        with ZipFile(HOST_ARCHIVE) as source:
            for entry in source.infolist():
                name = entry.filename
                if entry.is_dir() or not (name in ('.doorstop_version', 'doorstop_config.ini', 'winhttp.dll') or
                                          name.startswith(('BepInEx/core/', 'dotnet/'))):
                    continue
                with source.open(entry) as stream:
                    digests['host/' + name] = hashlib.file_digest(stream, 'sha256').hexdigest()
        for name in [*sources, 'Mymod.FM27.csproj']:
            shutil.copyfile(NATIVE / name, build / name)
            files['source/native/Mymod.FM27/' + name] = build / name
        if f'"Mymod FM27 Portrait Panel", "{VERSION}")]' not in (build / 'Plugin.cs').read_text('utf-8'):
            raise ValueError('Review the test release version before packaging.')
        config = work / 'NuGet.Config'
        config.write_text('<configuration><packageSources><clear/></packageSources></configuration>', 'utf-8')
        env = {**os.environ, 'DOTNET_CLI_HOME': str(tools / 'dotnet-home'),
               'NUGET_PACKAGES': str(tools / 'nuget'), 'DOTNET_CLI_TELEMETRY_OPTOUT': '1',
               'DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE': '1'}
        dotnet = find_dotnet(tools)
        subprocess.run([dotnet, 'restore', '--configfile', str(config), '-p:NuGetAudit=false'],
                       cwd=build, env=env, check=True)
        subprocess.run([dotnet, 'build', '-c', 'Release', '--no-restore', '-p:DebugType=None',
                        '-p:DebugSymbols=false', '-p:GameDir=' + str(game_dir)],
                       cwd=build, env=env, check=True)
        dll = build / 'bin/Release/net6.0/Mymod.FM27.dll'
        contents = dll.read_bytes().lower()
        if b'\\users\\' in contents or '\\users\\'.encode('utf-16-le') in contents:
            raise ValueError('Release DLL contains a local user path.')
        files['plugin/Mymod.FM27.dll'] = dll
        compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        csc = [str(compiler), '/nologo', '/target:winexe', '/platform:anycpu', '/codepage:65001',
               '/optimize+', '/warnaserror+', '/reference:System.Windows.Forms.dll', '/reference:System.Drawing.dll']
        for name in ('Installer.cs', 'Recovery.cs'):
            shutil.copyfile(INSTALLER / name, work / name)
            files['source/native/Mymod.Installer/' + name] = work / name
        setup = work / '安装头像工具.exe'
        recovery = work / '安全停用头像工具.exe'
        subprocess.run([*csc, '/out:' + str(setup), str(work / 'Installer.cs')], check=True)
        subprocess.run([*csc, '/main:Mymod.Installer.RecoveryForm', '/out:' + str(recovery),
                        str(work / 'Installer.cs'), str(work / 'Recovery.cs')], check=True)
        files[setup.name] = setup
        files[recovery.name] = recovery
        files.update(build_uninstaller(work / 'uninstall', files, dll))
        files['runtime/卸载头像工具.exe'] = files['卸载头像工具.exe']
        # Keep the user's unpacked installer small. Setup reads these archives directly
        # into the final installation directories instead of making another expanded copy.
        runtime_zip = work / 'runtime.zip'
        with ZipFile(runtime_zip, 'w', ZIP_DEFLATED) as payload:
            for relative, path in sorted(files.items()):
                if relative.startswith('runtime/'):
                    payload.write(path, relative[8:])
        for name in ('Install.ps1', 'Update.ps1'):
            script = work / name
            script.write_bytes(files[name].read_text('utf-8-sig').encode('utf-8-sig'))
            files[name] = script
        for relative, path in files.items():
            with path.open('rb') as stream:
                digests[relative] = hashlib.file_digest(stream, 'sha256').hexdigest()
        published = {name: path for name, path in files.items() if not name.startswith('runtime/')}
        published['payload/host.zip'] = HOST_ARCHIVE
        published['payload/runtime.zip'] = runtime_zip
        digests['payload/host.zip'] = HOST_SHA256
        with runtime_zip.open('rb') as stream:
            digests['payload/runtime.zip'] = hashlib.file_digest(stream, 'sha256').hexdigest()
        manifest = ''.join(digest + '  ' + name + '\n' for name, digest in sorted(digests.items()))
        archive = work / (release_name + '.zip')
        with ZipFile(archive, 'w', ZIP_DEFLATED) as package_zip:
            for relative, path in sorted(published.items()):
                package_zip.write(path, relative, compress_type=ZIP_STORED if relative.startswith('payload/') else ZIP_DEFLATED)
            package_zip.writestr('FILES.sha256', manifest)
        audit = work / (release_name + '.files.sha256')
        audit.write_bytes(manifest.encode('utf-8'))
        archive.replace(output_dir / archive.name)
        audit.replace(output_dir / audit.name)
        # Retain this release's program identities for later updates and uninstallers.
        catalog = json.loads(files['source/native/Mymod.Installer/KnownFiles.json'].read_text('utf-8'))
        # The tool cannot embed its own digest. Keep it for the next release instead;
        # this release's updater gets the current digest from the verified manifest.
        versions = catalog['runtime'].setdefault('卸载头像工具.exe', [])
        digest = digests['runtime/卸载头像工具.exe']
        if digest not in versions:
            versions.append(digest)
        catalog_bytes = (json.dumps(catalog, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        known_files = INSTALLER / 'KnownFiles.json'
        if known_files.read_bytes() != catalog_bytes:
            known_files.write_bytes(catalog_bytes)
        return output_dir / archive.name


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'local/releases')
    parser.add_argument('--prototype', action='store_true', help='Mark an internal pre-release archive.')
    args = parser.parse_args()
    print(package(args.game_dir.resolve(), args.output_dir.resolve(), args.prototype))
