"""Read-only resources shipped with the local runtime."""
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
WEBUI = PACKAGE_ROOT / 'webui'
BUILTIN_SKILLS = PACKAGE_ROOT / 'data' / 'skills'
