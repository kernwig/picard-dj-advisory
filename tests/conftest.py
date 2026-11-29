import sys
from pathlib import Path

# Import core/ as a top-level package, so the plugin's __init__.py (which
# needs Picard) is never loaded.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
