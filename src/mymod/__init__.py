"""FM portrait core. All private runtime data stays under local/."""
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The installer keeps examples beside run.py. A checkout keeps them under tools.
EXAMPLES = PROJECT_ROOT / 'examples'
if not EXAMPLES.is_dir():
    EXAMPLES = PROJECT_ROOT.parent / 'tools/examples'
VENDOR = PROJECT_ROOT / '.vendor'
if VENDOR.is_dir():
    sys.path.insert(0, str(VENDOR))
