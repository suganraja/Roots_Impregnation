"""Excel export of REAL stored records. Sheets:
  Report         - the standard report: Batch ID | Basket ID | Zone name | Entry time | Exit time | Actual time |
                   Total Duration | Tracking | Status   (one row per basket per tank visit)
  Batch Summary  - one line per Batch ID (its baskets, start, end, total, status, review notes)
  Event History  - every stored event of every basket
"""
from __future__ import annotations
import io
from datetime import date
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..batch_manager.queries import filtered, serialize
from ..database.session import session_scope
from ..zones.store import ZONE_TEMPLATES
from .rows import COLUMNS, apply_live, batch_summary, flatten, hms


def _style(ws):
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3A5F")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"
    for i, col in enumerate(ws.columns, 1):
        w = max((len(str(c.value)) if c.value is not None else 0) for c in col)
        ws.column_dimensions[get_column_letter(i)].width = min(60, max(12, w + 2))


def collect(date_from: date | None = None, date_to: date | None = None, status: str | None = None,
            live: dict | None = None, detail: bool = False) -> list[dict]:
    """Stored baskets as serialized records (oldest first), with the running timers overlaid when `live` is given."""
    zname = {t["zone_id"]: t["name"] for t in ZONE_TEMPLATES}
    with session_scope() as s:
        return [apply_live(serialize(b, zname, detail=detail), live or {}) for b in reversed(filtered(s, date_from, date_to, status))]


def build_workbook(date_from: date | None = None, date_to: date | None = None, status: str | None = None,
                   live: dict | None = None) -> bytes:
    baskets = collect(date_from, date_to, status, live, detail=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    ws.append([label for _, label in COLUMNS])
    for r in flatten(baskets):
        ws.append([r["batch_id"], r["basket_id"], r["zone_name"], r["last_processed_tank"],
                   r["reached_final_tank"], r["entry_at"] or "", r["exit_at"] or "",
                   hms(r["actual_s"]), hms(r["total_s"]), r["tracking"], r["status"]])
    wg = wb.create_sheet("Batch Summary")
    wg.append(["Batch ID", "Baskets", "No. of baskets", "Start", "End", "Total Duration",
               "Status", "Baskets entered process zone", "Last processed tanks"])
    for g in batch_summary(baskets):
        wg.append([g["batch_id"], g["baskets"], g["basket_count"], g["start_at"] or "", g["end_at"] or "",
                   hms(g["total_s"]), g["status"], g["reached_final_tank_count"], g["last_processed_tanks"]])
    we = wb.create_sheet("Event History")
    we.append(["Batch ID", "Basket ID", "Time", "Event", "Zone", "Detail"])
    for b in baskets:
        for e in b["events"]:
            we.append([b["batch_id"] or "", b["basket_id"], e["at"], e["type"], e["zone_id"], e["detail"]])
    for sheet in (ws, wg, we):
        _style(sheet)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
