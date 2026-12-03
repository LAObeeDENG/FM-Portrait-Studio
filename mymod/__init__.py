"""FM portrait core. All private runtime data stays under local/."""
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENDOR = PROJECT_ROOT / '.vendor'
if VENDOR.is_dir():
    sys.path.insert(0, str(VENDOR))
