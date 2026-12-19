"""DIGITAL DASHBOARD API - Impregnation Process Log Sheet (paper sheet-ku digital replacement).
Routes:  GET /api/digital-log            -> saved sheets list (history)
         GET /api/digital-log/suggest    -> detected batches-la irunthu auto-fill rows
         GET /api/digital-log/{id}       -> oru sheet
         POST /api/digital-log           -> puthu sheet save
         PUT /api/digital-log/{id}       -> sheet update
         DELETE /api/digital-log/{id}    -> sheet delete
         POST /api/digital-log/{id}/sign             -> digital signature (peyar + server date/time)
         DELETE /api/digital-log/{id}/sign/{role}    -> signature remove
         GET /api/digital-log/{id}/excel -> Excel download"""
from __future__ import annotations
from datetime import date, datetime
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from ..batch_manager.queries import filtered, serialize
from ..database.models import DigitalLog, User
from .auth import get_current_user, require_roles
from ..database.session import session_scope
from ..core.time_utils import utc_now
from ..reports.digital_log_excel import FOOTER_KEYS, ROW_FIELDS, SIGN_KEYS, build_log_workbook

router = APIRouter(prefix="/api/digital-log", tags=["digital-log"], dependencies=[Depends(get_current_user)])

MAX_ROWS = 30          # oru sheet-la max rows (paper-la 10, ippo extra venumna add panna mudiyum)


# ---------- REQUEST BODY ----------
# Frontend save panna anuppura data
class SheetBody(BaseModel):
    log_date: str                                   # YYYY-MM-DD
    shift: str = "I"
    operator_name: str = ""
    doc_no: str = "RC-MFG-17"
    rev_status: str = "01 / 01.03.2018"
    rows: list[dict] = Field(default_factory=list)
    footer: dict = Field(default_factory=dict)
    # NOTE: signatures inga vaangarathu illa. Sign panna /sign endpoint mattum (server time-oda)


# ---------- SIGN REQUEST BODY ----------
class SignBody(BaseModel):
    role: str          # operator | line_leader | section_incharge | qa
    name: str          # sign panravar peyar


# ---------- HELPERS ----------
def _parse_date(v: str | None) -> date | None:
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        raise HTTPException(400, f"Bad date '{v}', use YYYY-MM-DD")


def _s(v, n=80) -> str:
    """Edhuvaa irunthaalum safe-ah string-ah maathum (None -> '')."""
    return "" if v is None else str(v).strip()[:n]


def _clean(body: SheetBody, old_sigs: dict | None = None) -> dict:
    """Allowed keys mattum vachukkum, ella values-um string. JSON column-la save aagura data."""
    rows = [{k: _s(r.get(k)) for k in ROW_FIELDS} for r in body.rows[:MAX_ROWS]]
    return dict(doc_no=_s(body.doc_no, 40), rev_status=_s(body.rev_status, 40), rows=rows,
                footer={k: _s(body.footer.get(k), 200) for k in FOOTER_KEYS},
                signatures=old_sigs or {})          # signatures save-la maaraathu; /sign endpoint-la mattum maarum


def _sig(v):
    """Preserve old signatures and optional authenticated identity metadata."""
    if isinstance(v, dict):
        result = dict(name=_s(v.get("name"), 60), signed_at=_s(v.get("signed_at"), 30))
        if v.get("username"):
            result["username"] = _s(v.get("username"), 80)
        if v.get("user_id") is not None:
            result["user_id"] = v.get("user_id")
        return result
    return dict(name=_s(v, 60), signed_at="")


def _out(x: DigitalLog) -> dict:
    d = x.data or {}
    return dict(id=x.id, log_date=x.log_date.isoformat(), shift=x.shift, operator_name=x.operator_name,
                doc_no=d.get("doc_no", ""), rev_status=d.get("rev_status", ""), rows=d.get("rows", []),
                footer=d.get("footer", {}),
                signatures={k: _sig(v) for k, v in (d.get("signatures") or {}).items() if _sig(v)["name"]},
                updated_at=x.updated_at.isoformat(sep=" ", timespec="seconds"))


def _hm(ts: str | None) -> str:
    """'2026-11-23 11:02:41' -> '11:02'"""
    return ts[11:16] if ts and len(ts) >= 16 else ""


def _mins(sec) -> str:
    return "" if sec is None else f"{sec / 60:.1f}"


# ---------- LIST (HISTORY) ----------
@router.get("")
def list_sheets(date_from: str | None = None, date_to: str | None = None, shift: str | None = None):
    with session_scope() as s:
        q = s.query(DigitalLog)
        if _parse_date(date_from):
            q = q.filter(DigitalLog.log_date >= _parse_date(date_from))
        if _parse_date(date_to):
            q = q.filter(DigitalLog.log_date <= _parse_date(date_to))
        if shift:
            q = q.filter(DigitalLog.shift == shift)
        rows = q.order_by(DigitalLog.log_date.desc(), DigitalLog.id.desc()).limit(300).all()
        return [dict(id=x.id, log_date=x.log_date.isoformat(), shift=x.shift, operator_name=x.operator_name,
                     batches=sum(1 for r in (x.data or {}).get("rows", []) if r.get("part_no") or r.get("part_name")),
                     updated_at=x.updated_at.isoformat(sep=" ", timespec="seconds")) for x in rows]


# ---------- AUTO-FILL SUGGESTION ----------
# Antha date-la camera detect panna batches-la irunthu time + drain/cold wash timings eduthu rows-ah kudukkum.
# NOTE: /suggest route, /{sid} route-ku MUNNADI irukkanum (illana "suggest" ah id nu eduthukkum)
@router.get("/suggest")
def suggest(log_date: str):
    d = _parse_date(log_date)
    if not d:
        raise HTTPException(400, "log_date required")
    out = []
    with session_scope() as s:
        groups: dict = {}                                    # one log-sheet row per BATCH ID (its baskets together)
        for b in reversed(filtered(s, d, d)):                # oldest first
            groups.setdefault(b.group_id or b.batch_id, []).append(b)
        for ref, bs in groups.items():
            zs = [serialize(b)["zones"] for b in bs]
            starts = [b.process_start_at or b.first_detected_at for b in bs]
            ends = [b.process_end_at for b in bs]
            drain = max(sum(z.get(k, {}).get("duration_s") or 0 for k in ("Z2", "Z3")) for z in zs)     # Drain Tank 1 + 2
            cold = max((z.get("Z4", {}).get("duration_s") or 0) for z in zs)
            row = {k: "" for k in ROW_FIELDS}
            row.update(batch_ref=ref,
                       time_from=_hm(min(starts).isoformat(sep=" ")),
                       time_to=_hm(max(ends).isoformat(sep=" ")) if all(ends) else "",
                       drain_curing_min=_mins(drain) if drain else "",
                       cold_wash_min=_mins(cold or None))
            out.append(row)
    return dict(log_date=d.isoformat(), rows=out)


# ---------- GET ONE ----------
@router.get("/{sid}")
def get_sheet(sid: int):
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        return _out(x)


# ---------- CREATE ----------
@router.post("", dependencies=[Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN"))])
def create_sheet(body: SheetBody):
    d = _parse_date(body.log_date)
    if not d:
        raise HTTPException(400, "Date is required")
    with session_scope() as s:
        x = DigitalLog(log_date=d, shift=_s(body.shift, 10) or "I", operator_name=_s(body.operator_name, 120), data=_clean(body))
        s.add(x)
        s.flush()
        return _out(x)


# ---------- UPDATE ----------
@router.put("/{sid}", dependencies=[Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN"))])
def update_sheet(sid: int, body: SheetBody):
    d = _parse_date(body.log_date)
    if not d:
        raise HTTPException(400, "Date is required")
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        x.log_date, x.shift, x.operator_name = d, _s(body.shift, 10) or "I", _s(body.operator_name, 120)
        x.data = _clean(body, (x.data or {}).get("signatures", {}))   # puthu dict assign panrom, so SQLAlchemy change-ah detect pannum
        x.updated_at = utc_now()
        s.flush()
        return _out(x)


# ---------- DIGITAL SIGNATURE ----------
# Peyar + SERVER-oda date/time stamp pannum, so yaaru, eppo sign pannanga nu maatha mudiyaathu
@router.post("/{sid}/sign")
def sign_sheet(sid: int, body: SignBody, current_user: User = Depends(get_current_user)):
    if body.role not in SIGN_KEYS:
        raise HTTPException(400, "Unknown signature role")
    name = _s(current_user.full_name, 60)
    if not name:
        raise HTTPException(400, "Login account full name is missing")
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        d = dict(x.data or {})
        sigs = dict(d.get("signatures") or {})
        sigs[body.role] = dict(
            name=name,
            signed_at=datetime.now().isoformat(sep=" ", timespec="seconds"),
            user_id=current_user.id,
            username=current_user.username,
        )
        d["signatures"] = sigs
        x.data = d
        x.updated_at = utc_now()
        s.flush()
        return _out(x)


# ---------- REMOVE SIGNATURE ----------
@router.delete("/{sid}/sign/{role}", dependencies=[Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN"))])
def unsign_sheet(sid: int, role: str):
    if role not in SIGN_KEYS:
        raise HTTPException(400, "Unknown signature role")
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        d = dict(x.data or {})
        sigs = dict(d.get("signatures") or {})
        sigs.pop(role, None)
        d["signatures"] = sigs
        x.data = d
        s.flush()
        return _out(x)


# ---------- DELETE ----------
@router.delete("/{sid}", dependencies=[Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN"))])
def delete_sheet(sid: int):
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        s.delete(x)
    return dict(deleted=sid)


# ---------- EXCEL DOWNLOAD ----------
@router.get("/{sid}/excel")
def excel(sid: int):
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        data = build_log_workbook(_out(x))
        name = f"RCPL_log_sheet_{x.log_date:%Y%m%d}_shift{x.shift}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
