import sys
from pathlib import Path

# Import core/ as a top-level package, so the plugin's __init__.py (which
# needs Picard) is never loaded.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DATA = ROOT / "data"
