"""Write a private installation and save inventory without opening saves."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from mymod import PROJECT_ROOT
from mymod.fm import probe_environment
from mymod.store import write_json


if __name__ == "__main__":
    result = probe_environment()
    path = PROJECT_ROOT / "local" / "environment.json"
    write_json(path, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(path)
