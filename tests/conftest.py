import logging
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("NINE_LIVES_BACKEND", "memory")
os.environ.setdefault("NINE_LIVES_MODEL", "scripted")
os.environ.setdefault("NINE_LIVES_DATA_DIR", str(ROOT / "data"))
logging.disable(logging.CRITICAL)
