"""Build a source-only delivery archive; excludes original inputs and browser data."""
import hashlib
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))
from creator_fill import __version__

if __name__ == '__main__':
    destination = ROOT / 'release'
    destination.mkdir(exist_ok=True)
    output = destination / f'CreatorFill-source-{__version__}.zip'
    files = [ROOT / name for name in ('main.py', 'README.md', 'requirements.txt', 'requirements-windows.txt', 'requirements-tested.txt', '.gitignore')]
    if (ROOT / '.github').exists():
        files.extend(p for p in (ROOT / '.github').rglob('*') if p.is_file())
    for name in ('creator_fill', 'config', 'scripts', 'tests', 'docs', 'reports'):
        files.extend(p for p in (ROOT / name).rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc')
    with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(set(files)):
            bundle.write(path, f'CreatorFill-source-{__version__}/' + str(path.relative_to(ROOT)))
    with zipfile.ZipFile(output) as bundle:
        assert bundle.testzip() is None
        assert not any('/data/' in n or '/inputs/' in n or n.endswith(('.sqlite', '.log')) for n in bundle.namelist())
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    (destination / f'SHA256SUMS-{__version__}.txt').write_text(digest + '  ' + output.name + '\n', encoding='ascii')
    print(f'{output.name}: {output.stat().st_size} bytes; SHA-256 {digest}')
