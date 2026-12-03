"""Stage the pinned Win64 Python helper for release builders. Players need no Python installer."""
import argparse
import hashlib
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE = ROOT / 'local/tools/portable-downloads'
DEFAULT_RUNTIME = ROOT / 'local/tools/portable-python-3.13.17/python'
# CPython's official release page and the SHA-256 digests published by PyPI.
ARCHIVES = (
    ('https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip',
     '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'),
    ('https://files.pythonhosted.org/packages/d7/ed/1b16fb66a37e1b9e41370b93b2c614c7da761a5b2a41dc333f7af4639962/'
     'pillow-13.0.0-cp313-cp313-win_amd64.whl', '9dda0788a9932776a75d8bcc020076edc308ce2508b51f6739a45e3158b3fc42'),
    ('https://files.pythonhosted.org/packages/a6/d2/279aa075ea72953fe47f7b32a33d1e80442f16c5b4d8ec8e6691a88e1848/'
     'fmsave-0.14.9-py3-none-any.whl', '94836dffddbd06443d596f8c00a84df75c20d863ba23bdd5055a99a27b194596'),
    ('https://files.pythonhosted.org/packages/91/83/cb02455f792b9c080a21f1c3260b28ee94a080dc38da0046ab16072c6cb6/'
     'backports_zstd-1.8.1-cp313-cp313-win_amd64.whl', '5722220abdba4cb308d1c0f1092d74a3ab817feacca7f03c301d4599a67fbb69'),
)


def _archive(url, expected, cache):
    archive = cache / url.rsplit('/', 1)[1]
    with TemporaryDirectory(dir=cache) as temp:
        source = archive
        if not archive.exists():
            source = Path(temp) / archive.name
            with urlopen(url, timeout=90) as response, source.open('wb') as output:
                shutil.copyfileobj(response, output)
        with source.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise ValueError(f'Archive checksum mismatch: {archive.name}')
        if source != archive:
            source.replace(archive)
    return archive


def prepare_portable_runtime(destination=DEFAULT_RUNTIME, cache=DEFAULT_CACHE):
    """Build a new python/ directory. All upstream license and distribution files stay with it."""
    destination, cache = Path(destination), Path(cache)
    if destination.exists():
        raise FileExistsError(f'Choose a new staging directory or package the existing runtime: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / 'python'
        for url, expected in ARCHIVES:
            archive = _archive(url, expected, cache)
            with ZipFile(archive) as source:
                source.extractall(stage / 'packages' if archive.suffix == '.whl' else stage)
        # Paths are relative to the interpreter. The parent contains the shipped run.py and mymod/.
        (stage / 'python313._pth').write_text('python313.zip\n.\npackages\n..\n', encoding='ascii')
        stage.rename(destination)
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument('--cache', type=Path, default=DEFAULT_CACHE)
    args = parser.parse_args()
    print(prepare_portable_runtime(args.output, args.cache))
