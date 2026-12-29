"""Excel export for the DIGITAL DASHBOARD (Impregnation Process Log Sheet).
Paper log sheet-oda same layout-la Excel file build pannum (openpyxl)."""
from __future__ import annotations
import io
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

# ---------- TABLE COLUMNS ----------
# (key, label, group heading, type, width)   type: n = number, t = text, x = time (text)
# NOTE: frontend DigitalDashboard.jsx-la irukka COLS-oda keys same-ah irukkanum
ROW_COLS = [
    ("time_from", "From Time", "Time", "x", 9),
    ("time_to", "To Time", "Time", "x", 9),
    ("part_no", "Part No", "Part", "t", 11),
    ("part_name", "Part Name", "Part", "t", 22),
    ("planned_qty", "Planned Qty", "Qty", "n", 10),
    ("prod_qty", "Production Qty", "Qty", "n", 11),
    ("resin_ratio_ltr", "Resin Litre", "Resin & Vazza Mixing Ratio", "n", 10),
    ("resin_ratio_gm", "Vazza Gram", "Resin & Vazza Mixing Ratio", "n", 10),
    ("dry_cycle_min", "Dry Vacuum Cycle Time (min)", "Dry Vacuum", "n", 11),
    ("dry_vacuum_hg", "Vacuum Pressure (Hg)", "Dry Vacuum", "t", 11),
    ("wet_resin_level", 'Resin Level (1" above)', "Wet Vacuum", "t", 12),
    ("wet_cycle_min", "Wet Vacuum Cycle Time (min)", "Wet Vacuum", "n", 11),
    ("pressure_kgcm2", "Pressure (kg/cm²)", "Pressure Cycle", "n", 10),
    ("pressure_cycle_min", "Pressure Cycle Time (min)", "Pressure Cycle", "n", 11),
    ("drain_curing_min", "Drain Tank Resin Curing Time (min)", "Drain / Cold Wash", "n", 12),
    ("cold_wash_min", "Cold Wash Cycle Time (min)", "Drain / Cold Wash", "n", 11),
    ("hot_cure_temp", "Hot Cure Water Temp (°C)", "Hot Cure", "n", 11),
    ("hot_cure_min", "Hot Cure Cycle Time (min)", "Hot Cure", "n", 10),
    ("energy_meter_reading", "Energy Meter Reading", "Energy", "t", 12),
    ("air_cleaning_qty", "Air Cleaning Qty", "Final Qty (nos)", "n", 10),
    ("blue_mark_qty", "Blue Mark Qty", "Final Qty (nos)", "n", 10),
    ("inspection_qty", "Inspection Qty", "Final Qty (nos)", "n", 10),
]
# batch_ref = detected RCPL batch id; resin_ratio preserved for backward compatibility with older saved sheets
ROW_FIELDS = [c[0] for c in ROW_COLS] + ["resin_ratio", "batch_ref"]

# ---------- FOOTER + SIGNATURE KEYS ----------
FOOTER_KEYS = ["resin_capacity", "total_batch", "running_time", "idle_time", "idle_reason", "chiller_temp", "gel_test",
               "bd1_from", "bd1_to", "bd2_from", "bd2_to", "cold_change_from", "cold_change_to",
               "hot_change_from", "hot_change_to"]
SIGN_KEYS = ["operator", "line_leader", "section_incharge", "qa"]


# ---------- HELPERS ----------
def to_num(v):
    """'22' -> 22, '4.5' -> 4.5, 'abc' -> None"""
    try:
        f = float(str(v).strip())
    except (ValueError, TypeError):
        return None
    return int(f) if f.is_integer() else f


def item_summary(rows: list[dict]) -> list[tuple]:
    """Item wise production summary: same part no + part name-ku production qty-ah total pannum."""
    acc: dict = {}
    for r in rows:
        q = to_num(r.get("prod_qty"))
        pn, nm = str(r.get("part_no", "")).strip(), str(r.get("part_name", "")).strip()
        if q is None or not (pn or nm):
            continue
        acc[(pn, nm)] = acc.get((pn, nm), 0) + q
    return [(k[0], k[1], v) for k, v in acc.items()]


def sig_text(v) -> str:
    """Signature-ah Excel cell text-ah maathum:  NAME / Digitally signed / DD-MM-YYYY HH:MM:SS"""
    if isinstance(v, str):
        return v
    if not isinstance(v, dict) or not v.get("name"):
        return ""
    t = v.get("signed_at") or ""
    when = f"{t[8:10]}-{t[5:7]}-{t[0:4]}  {t[11:19]}" if len(t) >= 19 else ""
    return f"{v['name']}\nDigitally signed\n{when}".strip()


def _batch_count(rows: list[dict]) -> int:
    return sum(1 for r in rows if r.get("part_no") or r.get("part_name") or r.get("prod_qty"))


# ---------- MAIN BUILDER ----------
def build_log_workbook(d: dict) -> bytes:
    rows, footer, sig = d.get("rows", []), d.get("footer", {}), d.get("signatures", {})
    wb = Workbook()
    ws = wb.active
    ws.title = "Log Sheet"
    thin = Side(style="thin", color="888888")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    navy = PatternFill("solid", fgColor="1F3A5F")
    grey = PatternFill("solid", fgColor="E8EDF3")
    last = len(ROW_COLS) + 1                      # +1 for the Batch No column

    def put(r, c, v="", bold=False, fill=None, white=False, to_c=None, wrap=True, align="center", border=True):
        """Oru cell (alladhu merged range) ezhudhum."""
        cell = ws.cell(row=r, column=c, value=v)
        if to_c and to_c > c:
            ws.merge_cells(start_row=r, start_column=c, end_row=r, end_column=to_c)
        for cc in range(c, (to_c or c) + 1):
            x = ws.cell(row=r, column=cc)
            if border:
                x.border = box
            if fill:
                x.fill = fill
        cell.font = Font(bold=bold, color="FFFFFF" if white else "000000")
        cell.alignment = Alignment(horizontal=align, vertical="center", wrap_text=wrap)
        return cell

    # --- title rows ---
    put(1, 1, "ROOTS CAST PRIVATE LTD., COIMBATORE", bold=True, to_c=last).font = Font(bold=True, size=14)
    put(2, 1, "IMPREGNATION PROCESS LOG SHEET", bold=True, to_c=last)
    ws.row_dimensions[1].height = 24

    # --- header info row: (label col, label, value col from, value col to, value) ---
    info = [(1, "Operator Name", 2, 5, d.get("operator_name", "")), (6, "Date", 7, 8, d.get("log_date", "")),
            (9, "Shift", 10, 10, d.get("shift", "")), (11, "Doc No", 12, 14, d.get("doc_no", "")),
            (15, "Rev. status / Date", 16, 18, d.get("rev_status", ""))]
    for lc, lab, vc, vt, val in info:
        put(3, lc, lab, bold=True, fill=grey)
        put(3, vc, val, to_c=vt)
    ws.row_dimensions[3].height = 32

    # --- table header (row 5 = groups, row 6 = labels) ---
    put(5, 1, "Batch No", bold=True, fill=navy, white=True).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.merge_cells(start_row=5, start_column=1, end_row=6, end_column=1)
    ws.cell(row=6, column=1).border = box
    c = 2
    while c <= last:                                           # same group-ah irukkura columns-ah merge pannum
        grp = ROW_COLS[c - 2][2]
        e = c
        while e + 1 <= last and ROW_COLS[e - 1][2] == grp:
            e += 1
        put(5, c, grp, bold=True, fill=navy, white=True, to_c=e)
        c = e + 1
    for i, col in enumerate(ROW_COLS, start=2):
        put(6, i, col[1], bold=True, fill=navy, white=True)
        ws.column_dimensions[get_column_letter(i)].width = col[4]
    ws.column_dimensions["A"].width = 9
    ws.row_dimensions[6].height = 48

    # --- data rows ---
    r0 = 7
    for n, row in enumerate(rows, start=1):
        r = r0 + n - 1
        put(r, 1, n)
        for i, col in enumerate(ROW_COLS, start=2):
            v = row.get(col[0], "")
            if col[3] == "n":
                v = to_num(v) if to_num(v) is not None else v
            put(r, i, v if v != "" else None)
    r = r0 + len(rows)

    # --- totals row ---
    put(r, 1, "Total", bold=True, fill=grey, to_c=4)
    for i, col in enumerate(ROW_COLS, start=2):
        if col[0] in ("planned_qty", "prod_qty", "air_cleaning_qty", "blue_mark_qty", "inspection_qty"):
            put(r, i, sum(to_num(x.get(col[0])) or 0 for x in rows), bold=True, fill=grey)
        elif i > 4:
            put(r, i, None, fill=grey)
    r += 2

    # --- item wise production summary ---
    put(r, 1, "Item Wise Production Summary", bold=True, fill=navy, white=True, to_c=8)
    r += 1
    put(r, 1, "Part no", bold=True, fill=grey, to_c=2)
    put(r, 3, "Part name", bold=True, fill=grey, to_c=6)
    put(r, 7, "Total qty (nos)", bold=True, fill=grey, to_c=8)
    for pn, nm, q in item_summary(rows):
        r += 1
        put(r, 1, pn, to_c=2)
        put(r, 3, nm, to_c=6, align="left")
        put(r, 7, q, to_c=8)
    r += 2

    # --- footer details (label | value) ---
    def kv(label, value):
        nonlocal r
        put(r, 1, label, bold=True, fill=grey, to_c=5, align="left")
        put(r, 6, value if value not in ("", None) else "-", to_c=10, align="left")
        r += 1

    def rng(a, b):
        return f"{footer.get(a, '') or '-'}  to  {footer.get(b, '') or '-'}"

    kv("Resin actual capacity in resin tank", footer.get("resin_capacity", ""))
    kv("Total batch", footer.get("total_batch") or _batch_count(rows))
    kv("Total running time (hrs)", footer.get("running_time", ""))
    kv("Total idle time (hrs)", footer.get("idle_time", ""))
    kv("Reason for idle", footer.get("idle_reason", ""))
    kv("Machine breakdown 1 (from - to)", rng("bd1_from", "bd1_to"))
    kv("Machine breakdown 2 (from - to)", rng("bd2_from", "bd2_to"))
    kv("Cold wash tank water changing time", rng("cold_change_from", "cold_change_to"))
    kv("Hot cure tank water changing time", rng("hot_change_from", "hot_change_to"))
    kv("Chiller temperature (°C)", footer.get("chiller_temp", ""))
    kv("Gel test", footer.get("gel_test", ""))
    r += 1

    # --- signatures ---
    for j, (key, lab) in enumerate([("operator", "Operator Signature"), ("line_leader", "Line Leader Signature"),
                                    ("section_incharge", "Section Incharge Signature"), ("qa", "QA Signature")]):
        cs = 1 + j * 5
        put(r, cs, lab, bold=True, fill=grey, to_c=cs + 3)
        put(r + 1, cs, sig_text(sig.get(key)), to_c=cs + 3, bold=True)
    ws.row_dimensions[r + 1].height = 52

    # --- print setup: A4 landscape, 1 page wide ---
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.freeze_panes = "B7"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
