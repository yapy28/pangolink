"""Make scripts/ importable and locate the current run directory."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
# the latest run with proposals, as the pipeline and the dashboard use it
RUN_DIR = sorted(p.parent for p in (ROOT / "data" / "output").glob("*/keep_decisions.csv"))[-1]
