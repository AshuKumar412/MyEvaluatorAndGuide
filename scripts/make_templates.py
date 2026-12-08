"""Generate templates/PlacementPro_Template.xlsx."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.exporter import build_template_workbook_bytes

OUT_PATH = ROOT / "templates" / "PlacementPro_Template.xlsx"
OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
OUT_PATH.write_bytes(build_template_workbook_bytes())
print(f"Wrote {OUT_PATH}")
