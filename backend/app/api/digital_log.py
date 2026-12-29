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
from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_

from ..batch_manager.queries import filtered, serialize
from ..database.global_live_models import GlobalBasket, GlobalZoneVisit
from ..database.models import DigitalLog, User
from ..database.models_ext import ProductMaster, ProductPart, ProductRecipeVersion, UserApprovalRole
from ..services.process_rules import get_duration_limits
from .auth import get_current_user, require_roles
from ..database.session import session_scope
from ..core.time_utils import utc_now
from ..reports.digital_log_excel import FOOTER_KEYS, ROW_FIELDS, SIGN_KEYS, build_log_workbook

router = APIRouter(prefix="/api/digital-log", tags=["digital-log"], dependencies=[Depends(get_current_user)])
# Dedicated router for Product & Process Master so dynamic /{sid} routes can NEVER shadow /products
products_router = APIRouter(
    prefix="/api/digital-log/products",
    tags=["product-process-master"],
    dependencies=[Depends(get_current_user)],
)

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
    recipe_snapshot: dict | None = None
    row_snapshots: list[dict | None] | None = None
    verification: dict | None = None
    # NOTE: signatures inga vaangarathu illa. Sign panna /sign or /approve endpoint mattum (server time-oda)


class ProductRecipeParamsBody(BaseModel):
    recipe_name: str = "Standard Recipe"
    effective_date: str = ""
    notes: str = ""
    resin_ratio_ltr: str = ""
    resin_ratio_gm: str = ""
    resin_ratio: str = ""
    dry_cycle_min: str = ""
    dry_vacuum_hg: str = ""
    wet_resin_level: str = ""
    wet_cycle_min: str = ""
    pressure_kgcm2: str = ""
    pressure_cycle_min: str = ""
    drain_curing_min: str = ""
    cold_wash_min: str = ""
    hot_cure_temp: str = ""
    hot_cure_min: str = ""


class ProductPartItemBody(BaseModel):
    part_no: str
    part_name: str


class ProductCreateBody(BaseModel):
    part_no: str = ""
    part_name: str = ""
    parts: list[ProductPartItemBody] = Field(default_factory=list)
    description: str = ""
    is_active: bool = True
    recipe: ProductRecipeParamsBody = Field(default_factory=ProductRecipeParamsBody)


class ProductUpdateBody(BaseModel):
    part_name: str | None = None
    parts: list[ProductPartItemBody] | None = None
    description: str | None = None
    is_active: bool | None = None


class ApprovalActionBody(BaseModel):
    role: str          # operator | line_leader | section_incharge | qa
    remarks: str = ""
    override: bool = False
    override_reason: str = ""


class RejectActionBody(BaseModel):
    role: str
    reason: str


class ApprovalRoleAssignBody(BaseModel):
    approval_roles: list[str] = Field(default_factory=list)


VALID_APPROVAL_ROLES = ("OPERATOR", "LINE_LEADER", "SECTION_INCHARGE", "QA")


RECIPE_PARAM_KEYS = (
    "resin_ratio_ltr",
    "resin_ratio_gm",
    "resin_ratio",
    "dry_cycle_min",
    "dry_vacuum_hg",
    "wet_resin_level",
    "wet_cycle_min",
    "pressure_kgcm2",
    "pressure_cycle_min",
    "drain_curing_min",
    "cold_wash_min",
    "hot_cure_temp",
    "hot_cure_min",
)
NUMERIC_RECIPE_KEYS = {
    "resin_ratio_ltr",
    "resin_ratio_gm",
    "dry_cycle_min",
    "wet_cycle_min",
    "pressure_kgcm2",
    "pressure_cycle_min",
    "drain_curing_min",
    "cold_wash_min",
    "hot_cure_temp",
    "hot_cure_min",
}
APPROVAL_FLOW = [
    ("operator", "OPERATOR_SIGNED"),
    ("line_leader", "LINE_LEADER_VERIFIED"),
    ("section_incharge", "SECTION_INCHARGE_APPROVED"),
    ("qa", "FINAL_APPROVED"),
]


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


def _clean(
    body: SheetBody,
    old_sigs: dict | None = None,
    old_snapshot: dict | None = None,
    old_row_snapshots: list | None = None,
    old_approval: dict | None = None,
    old_verification: dict | None = None,
) -> dict:
    """Allowed keys mattum vachukkum, ella values-um string. JSON column-la save aagura data."""
    rows = [{k: _s(r.get(k)) for k in ROW_FIELDS} for r in body.rows[:MAX_ROWS]]
    snap = body.recipe_snapshot if body.recipe_snapshot is not None else old_snapshot
    clean_snap = None
    if isinstance(snap, dict):
        clean_snap = dict(
            part_no=_s(snap.get("part_no"), 80),
            part_name=_s(snap.get("part_name"), 120),
            recipe_version=_s(snap.get("recipe_version"), 60),
            source_sheet_id=snap.get("source_sheet_id"),
            source_date=_s(snap.get("source_date"), 20),
            applied_at=_s(snap.get("applied_at"), 40),
            params={k: _s(v, 80) for k, v in (snap.get("params") or {}).items() if k in ROW_FIELDS},
        )
    row_snaps = body.row_snapshots if body.row_snapshots is not None else old_row_snapshots
    verif = body.verification if body.verification is not None else (old_verification or {})
    clean_verif = dict(
        operator_remarks=_s(verif.get("operator_remarks"), 500),
        qa_remarks=_s(verif.get("qa_remarks"), 500),
        rework_qty=_s(verif.get("rework_qty"), 40),
    )
    approval = old_approval or dict(status="DRAFT", history=[])
    return dict(doc_no=_s(body.doc_no, 40), rev_status=_s(body.rev_status, 40), rows=rows,
                footer={k: _s(body.footer.get(k), 200) for k in FOOTER_KEYS},
                recipe_snapshot=clean_snap,
                row_snapshots=(row_snaps[:MAX_ROWS] if isinstance(row_snaps, list) else []),
                approval_workflow=approval,
                verification=clean_verif,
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
                recipe_snapshot=d.get("recipe_snapshot"),
                row_snapshots=d.get("row_snapshots") or [],
                approval_workflow=d.get("approval_workflow") or dict(status="DRAFT", history=[]),
                verification=d.get("verification") or dict(operator_remarks="", qa_remarks="", rework_qty=""),
                signatures={k: _sig(v) for k, v in (d.get("signatures") or {}).items() if _sig(v)["name"]},
                updated_at=x.updated_at.isoformat(sep=" ", timespec="seconds"))


def _validate_recipe_params(body: ProductRecipeParamsBody) -> dict:
    params: dict[str, str] = {}
    for k in RECIPE_PARAM_KEYS:
        raw = _s(getattr(body, k, ""), 60)
        if k in NUMERIC_RECIPE_KEYS and raw != "":
            try:
                val = float(raw)
                if val < 0:
                    raise HTTPException(422, f"{k} must be non-negative")
            except ValueError:
                raise HTTPException(422, f"{k} must be a valid number")
        params[k] = raw
    # Compose combined resin_ratio string if ltr/gm provided
    if not params["resin_ratio"] and (params["resin_ratio_ltr"] or params["resin_ratio_gm"]):
        params["resin_ratio"] = f"{params['resin_ratio_ltr']} : {params['resin_ratio_gm']}".strip(" :")
    return params


def _recipe_out(r: ProductRecipeVersion) -> dict:
    return dict(
        id=r.id,
        product_id=r.product_id,
        recipe_name=r.recipe_name,
        version_no=r.version_no,
        version_label=r.version_label,
        effective_date=r.effective_date,
        is_active=bool(r.is_active),
        params=r.params or {},
        notes=r.notes or "",
        created_by=r.created_by,
        updated_by=r.updated_by,
        created_at=r.created_at.isoformat(sep=" ", timespec="seconds") if r.created_at else None,
    )


def _normalize_parts(
    parts_body: list[ProductPartItemBody] | None,
    fallback_part_no: str = "",
    fallback_part_name: str = "",
) -> list[tuple[str, str]]:
    """Validate and normalize one or more (part_no, part_name) pairs."""
    pairs: list[tuple[str, str]] = []
    if parts_body:
        for idx, item in enumerate(parts_body, start=1):
            pno = _s(item.part_no, 80)
            pname = _s(item.part_name, 160)
            if not pno and not pname:
                continue
            if not pno or not pname:
                raise HTTPException(422, f"Part row {idx}: both Part Number and Part Name are required")
            pairs.append((pno, pname))
    elif fallback_part_no or fallback_part_name:
        pno = _s(fallback_part_no, 80)
        pname = _s(fallback_part_name, 160)
        if not pno or not pname:
            raise HTTPException(422, "Part Number and Part Name are required")
        pairs.append((pno, pname))

    if not pairs:
        raise HTTPException(422, "At least one Part Number and Part Name pair is required")

    seen_nos: set[str] = set()
    for pno, _ in pairs:
        key = pno.lower()
        if key in seen_nos:
            raise HTTPException(422, f"Duplicate Part Number '{pno}' in the same product")
        seen_nos.add(key)
    return pairs


def _check_part_numbers_available(s, part_nos: list[str], exclude_product_id: int | None = None) -> None:
    lower_nos = [p.lower() for p in part_nos]
    master_q = s.query(ProductMaster).filter(func.lower(ProductMaster.part_no).in_(lower_nos))
    if exclude_product_id is not None:
        master_q = master_q.filter(ProductMaster.id != exclude_product_id)
    hit_master = master_q.first()
    if hit_master is not None:
        raise HTTPException(409, f"Product with Part Number '{hit_master.part_no}' already exists")

    part_q = s.query(ProductPart).filter(func.lower(ProductPart.part_no).in_(lower_nos))
    if exclude_product_id is not None:
        part_q = part_q.filter(ProductPart.product_id != exclude_product_id)
    hit_part = part_q.first()
    if hit_part is not None:
        raise HTTPException(409, f"Part Number '{hit_part.part_no}' is already registered under another product")


def _part_out(pt: ProductPart) -> dict:
    return dict(
        id=pt.id,
        product_id=pt.product_id,
        part_no=pt.part_no,
        part_name=pt.part_name,
        sort_order=pt.sort_order,
        is_active=bool(pt.is_active),
    )


def _product_out(
    p: ProductMaster,
    recipes: list[ProductRecipeVersion],
    parts: list[ProductPart] | None = None,
) -> dict:
    ordered = sorted(recipes, key=lambda r: r.version_no, reverse=True)
    if parts:
        part_items = [_part_out(pt) for pt in sorted(parts, key=lambda x: (x.sort_order, x.id))]
    else:
        part_items = [
            dict(
                id=None,
                product_id=p.id,
                part_no=p.part_no,
                part_name=p.part_name,
                sort_order=0,
                is_active=bool(p.is_active),
            )
        ]
    return dict(
        id=p.id,
        part_no=p.part_no,
        part_name=p.part_name,
        parts=part_items,
        description=p.description or "",
        is_active=bool(p.is_active),
        created_by=p.created_by,
        updated_by=p.updated_by,
        created_at=p.created_at.isoformat(sep=" ", timespec="seconds") if p.created_at else None,
        updated_at=p.updated_at.isoformat(sep=" ", timespec="seconds") if p.updated_at else None,
        latest_recipe=_recipe_out(ordered[0]) if ordered else None,
        recipe_count=len(ordered),
    )


def _get_user_approval_roles(s, user_id: int) -> list[str]:
    row = s.get(UserApprovalRole, user_id)
    if row is None or not isinstance(row.approval_roles, list):
        return []
    return [r for r in row.approval_roles if r in VALID_APPROVAL_ROLES]


# ---------- APPROVAL ROLE MAPPING ENDPOINTS ----------
@router.get("/my-approval-roles")
def my_approval_roles(current_user: User = Depends(get_current_user)):
    with session_scope() as s:
        roles = _get_user_approval_roles(s, current_user.id)
    return dict(
        user_id=current_user.id,
        username=current_user.username,
        role=current_user.role,
        is_admin=current_user.role in ("ADMIN", "SUPER_ADMIN"),
        is_super_admin=current_user.role == "SUPER_ADMIN",
        approval_roles=roles,
        valid_roles=list(VALID_APPROVAL_ROLES),
    )


@router.get("/approval-roles", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def list_approval_roles():
    with session_scope() as s:
        users = s.query(User).filter(User.is_active.is_(True)).order_by(User.username.asc()).all()
        role_rows = {r.user_id: r for r in s.query(UserApprovalRole).all()}
        return dict(
            valid_roles=list(VALID_APPROVAL_ROLES),
            items=[
                dict(
                    user_id=u.id,
                    username=u.username,
                    full_name=u.full_name,
                    role=u.role,
                    approval_roles=[x for x in ((role_rows.get(u.id).approval_roles if role_rows.get(u.id) else []) or []) if x in VALID_APPROVAL_ROLES],
                    assigned_by=role_rows[u.id].assigned_by if u.id in role_rows else "",
                    updated_at=role_rows[u.id].updated_at.isoformat(sep=" ", timespec="seconds") if (u.id in role_rows and role_rows[u.id].updated_at) else None,
                )
                for u in users
            ],
        )


@router.put("/approval-roles/{user_id}", dependencies=[Depends(require_roles("ADMIN", "SUPER_ADMIN"))])
def assign_approval_roles(user_id: int, body: ApprovalRoleAssignBody, current_user: User = Depends(get_current_user)):
    cleaned = sorted({str(r).strip().upper() for r in body.approval_roles if str(r).strip()})
    invalid = [r for r in cleaned if r not in VALID_APPROVAL_ROLES]
    if invalid:
        raise HTTPException(422, f"Invalid approval role(s): {', '.join(invalid)}")
    actor = _s(current_user.username or current_user.full_name, 80)
    with session_scope() as s:
        u = s.get(User, user_id)
        if not u:
            raise HTTPException(404, "User not found")
        row = s.get(UserApprovalRole, user_id)
        if row is None:
            row = UserApprovalRole(user_id=user_id, approval_roles=cleaned, assigned_by=actor, updated_at=utc_now())
            s.add(row)
        else:
            row.approval_roles = cleaned
            row.assigned_by = actor
            row.updated_at = utc_now()
        s.flush()
        return dict(user_id=user_id, username=u.username, approval_roles=cleaned, assigned_by=actor)


# ---------- PRODUCT & PROCESS MASTER ENDPOINTS (DEDICATED ROUTER) ----------
@products_router.get("")
def list_products(q: str | None = None, include_inactive: bool = False):
    with session_scope() as s:
        qry = s.query(ProductMaster)
        if not include_inactive:
            qry = qry.filter(ProductMaster.is_active.is_(True))
        if q and q.strip():
            term = f"%{q.strip().lower()}%"
            part_match_pids = [
                row[0]
                for row in s.query(ProductPart.product_id)
                .filter(or_(
                    func.lower(ProductPart.part_no).like(term),
                    func.lower(ProductPart.part_name).like(term),
                ))
                .distinct()
                .all()
            ]
            conds = [
                func.lower(ProductMaster.part_no).like(term),
                func.lower(ProductMaster.part_name).like(term),
            ]
            if part_match_pids:
                conds.append(ProductMaster.id.in_(part_match_pids))
            qry = qry.filter(or_(*conds))
        products = qry.order_by(ProductMaster.part_no.asc()).all()
        pids = [p.id for p in products]
        rec_map: dict[int, list[ProductRecipeVersion]] = {pid: [] for pid in pids}
        part_map: dict[int, list[ProductPart]] = {pid: [] for pid in pids}
        if pids:
            for r in s.query(ProductRecipeVersion).filter(ProductRecipeVersion.product_id.in_(pids)).all():
                rec_map.setdefault(r.product_id, []).append(r)
            for pt in (
                s.query(ProductPart)
                .filter(ProductPart.product_id.in_(pids))
                .order_by(ProductPart.sort_order.asc(), ProductPart.id.asc())
                .all()
            ):
                part_map.setdefault(pt.product_id, []).append(pt)
        return dict(items=[_product_out(p, rec_map.get(p.id, []), part_map.get(p.id, [])) for p in products])


@products_router.post("")
def create_product(body: ProductCreateBody, current_user: User = Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN"))):
    pairs = _normalize_parts(body.parts, body.part_no, body.part_name)
    primary_no, primary_name = pairs[0]
    params = _validate_recipe_params(body.recipe)
    actor = _s(current_user.username or current_user.full_name, 80)
    with session_scope() as s:
        _check_part_numbers_available(s, [pno for pno, _ in pairs])
        p = ProductMaster(
            part_no=primary_no,
            part_name=primary_name,
            description=_s(body.description, 400),
            is_active=bool(body.is_active),
            created_by=actor,
            updated_by=actor,
        )
        s.add(p)
        s.flush()
        part_rows = []
        for idx, (pno, pname) in enumerate(pairs):
            pt = ProductPart(
                product_id=p.id,
                part_no=pno,
                part_name=pname,
                sort_order=idx,
                is_active=bool(body.is_active),
            )
            s.add(pt)
            part_rows.append(pt)
        r = ProductRecipeVersion(
            product_id=p.id,
            recipe_name=_s(body.recipe.recipe_name, 120) or "Standard Recipe",
            version_no=1,
            version_label="v1",
            effective_date=_s(body.recipe.effective_date, 20) or date.today().isoformat(),
            is_active=True,
            params=params,
            notes=_s(body.recipe.notes, 400),
            created_by=actor,
            updated_by=actor,
        )
        s.add(r)
        s.flush()
        return _product_out(p, [r], part_rows)


@products_router.get("/{pid}")
def get_product(pid: int = Path(..., gt=0)):
    with session_scope() as s:
        p = s.get(ProductMaster, pid)
        if not p:
            raise HTTPException(404, "Product not found")
        recipes = s.query(ProductRecipeVersion).filter(ProductRecipeVersion.product_id == pid).order_by(ProductRecipeVersion.version_no.desc()).all()
        parts = s.query(ProductPart).filter(ProductPart.product_id == pid).order_by(ProductPart.sort_order.asc(), ProductPart.id.asc()).all()
        out = _product_out(p, recipes, parts)
        out["recipes"] = [_recipe_out(r) for r in recipes]
        return out


@products_router.put("/{pid}")
def update_product(
    body: ProductUpdateBody,
    pid: int = Path(..., gt=0),
    current_user: User = Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN")),
):
    actor = _s(current_user.username or current_user.full_name, 80)
    with session_scope() as s:
        p = s.get(ProductMaster, pid)
        if not p:
            raise HTTPException(404, "Product not found")
        if body.parts is not None:
            pairs = _normalize_parts(body.parts)
            _check_part_numbers_available(s, [pno for pno, _ in pairs], exclude_product_id=pid)
            p.part_no, p.part_name = pairs[0]
            s.query(ProductPart).filter(ProductPart.product_id == pid).delete(synchronize_session=False)
            s.flush()
            part_rows = []
            active_flag = bool(body.is_active) if body.is_active is not None else bool(p.is_active)
            for idx, (pno, pname) in enumerate(pairs):
                pt = ProductPart(
                    product_id=pid,
                    part_no=pno,
                    part_name=pname,
                    sort_order=idx,
                    is_active=active_flag,
                )
                s.add(pt)
                part_rows.append(pt)
        else:
            if body.part_name is not None:
                pn = _s(body.part_name, 160)
                if not pn:
                    raise HTTPException(422, "Part Name cannot be empty")
                p.part_name = pn
            part_rows = s.query(ProductPart).filter(ProductPart.product_id == pid).order_by(ProductPart.sort_order.asc(), ProductPart.id.asc()).all()
        if body.description is not None:
            p.description = _s(body.description, 400)
        if body.is_active is not None:
            p.is_active = bool(body.is_active)
            for pt in part_rows:
                pt.is_active = bool(body.is_active)
        p.updated_by = actor
        p.updated_at = utc_now()
        recipes = s.query(ProductRecipeVersion).filter(ProductRecipeVersion.product_id == pid).all()
        s.flush()
        return _product_out(p, recipes, part_rows)


@products_router.get("/{pid}/recipes")
def list_product_recipes(pid: int = Path(..., gt=0)):
    with session_scope() as s:
        p = s.get(ProductMaster, pid)
        if not p:
            raise HTTPException(404, "Product not found")
        recipes = s.query(ProductRecipeVersion).filter(ProductRecipeVersion.product_id == pid).order_by(ProductRecipeVersion.version_no.desc()).all()
        return dict(items=[_recipe_out(r) for r in recipes])


@products_router.post("/{pid}/recipes")
def add_product_recipe_version(
    body: ProductRecipeParamsBody,
    pid: int = Path(..., gt=0),
    current_user: User = Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN")),
):
    params = _validate_recipe_params(body)
    actor = _s(current_user.username or current_user.full_name, 80)
    with session_scope() as s:
        p = s.get(ProductMaster, pid)
        if not p:
            raise HTTPException(404, "Product not found")
        existing = s.query(ProductRecipeVersion).filter(ProductRecipeVersion.product_id == pid).all()
        next_v = max((r.version_no for r in existing), default=0) + 1
        r = ProductRecipeVersion(
            product_id=pid,
            recipe_name=_s(body.recipe_name, 120) or "Standard Recipe",
            version_no=next_v,
            version_label=f"v{next_v}",
            effective_date=_s(body.effective_date, 20) or date.today().isoformat(),
            is_active=True,
            params=params,
            notes=_s(body.notes, 400),
            created_by=actor,
            updated_by=actor,
        )
        s.add(r)
        p.updated_by = actor
        p.updated_at = utc_now()
        s.flush()
        return _recipe_out(r)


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


# ---------- PRODUCT / RECIPE CATALOG FROM SAVED SHEETS ----------
@router.get("/recipes")
def list_saved_recipes():
    """Extract unique saved product/part process recipes from existing DigitalLog history (no invented values)."""
    seen: dict[str, dict] = {}
    with session_scope() as s:
        sheets = s.query(DigitalLog).order_by(DigitalLog.log_date.desc(), DigitalLog.id.desc()).limit(200).all()
        for x in sheets:
            d = x.data or {}
            rev = d.get("rev_status", "")
            for r in (d.get("rows") or []):
                part_no = _s(r.get("part_no"), 80)
                part_name = _s(r.get("part_name"), 120)
                if not part_no and not part_name:
                    continue
                key = f"{part_no.lower()}|{part_name.lower()}"
                if key in seen:
                    continue
                seen[key] = dict(
                    key=key,
                    part_no=part_no,
                    part_name=part_name,
                    recipe_version=rev or x.log_date.isoformat(),
                    source_sheet_id=x.id,
                    source_date=x.log_date.isoformat(),
                    params={k: _s(r.get(k)) for k in ROW_FIELDS if k not in {"time_from", "time_to", "batch_ref", "prod_qty", "air_cleaning_qty", "blue_mark_qty", "inspection_qty"}},
                )
    return dict(items=list(seen.values()))


def _recipe_min_to_s(val) -> float | None:
    try:
        n = float(val)
        return round(n * 60.0, 1) if n > 0 else None
    except (TypeError, ValueError):
        return None


# ---------- LIVE AI EXPECTED VS ACTUAL COMPARISON ----------
@router.get("/live-comparison")
def live_comparison(
    log_date: str,
    part_no: str | None = None,
    batch_id: str | None = None,
    recipe_sheet_id: int | None = None,
):
    """Compare product-specific recipe expected timings (when associated) separately from global tank limits."""
    d = _parse_date(log_date)
    if not d:
        raise HTTPException(400, "log_date required")
    start_dt = datetime(d.year, d.month, d.day, 0, 0, 0)
    end_dt = datetime(d.year, d.month, d.day, 23, 59, 59, 999999)
    stage_groups = [
        ("VIP Tank", ("Z1",), None),
        ("Drain Tank", ("Z2", "Z3"), "drain_curing_min"),
        ("Cold Wash", ("Z4", "Z6"), "cold_wash_min"),
        ("Hot Wash", ("Z5", "Z7"), "hot_cure_min"),
    ]
    with session_scope() as s:
        global_limits = get_duration_limits(s)

        # Build batch_id -> saved sheet row mapping for this date (only confirmed batch_ref links)
        batch_map: dict[str, dict] = {}
        day_sheets = s.query(DigitalLog).filter(DigitalLog.log_date == d).order_by(DigitalLog.id.desc()).all()
        for sh in day_sheets:
            sh_data = sh.data or {}
            sh_snap = sh_data.get("recipe_snapshot")
            for r in (sh_data.get("rows") or []):
                ref = _s(r.get("batch_ref"), 80)
                if ref and ref not in batch_map:
                    batch_map[ref] = dict(
                        part_no=_s(r.get("part_no"), 80),
                        part_name=_s(r.get("part_name"), 120),
                        params={k: _s(r.get(k)) for k in ROW_FIELDS},
                        recipe_snapshot=sh_snap,
                        sheet_id=sh.id,
                    )

        # Optional selected recipe metadata for explicit display (never blindly applied to unassociated baskets)
        selected_recipe = None
        if recipe_sheet_id is not None:
            src = s.get(DigitalLog, recipe_sheet_id)
            if src is not None:
                sd = src.data or {}
                for r in (sd.get("rows") or []):
                    if not part_no or _s(r.get("part_no"), 80).lower() == part_no.strip().lower():
                        selected_recipe = dict(
                            part_no=_s(r.get("part_no"), 80),
                            part_name=_s(r.get("part_name"), 120),
                            recipe_version=sd.get("rev_status", "") or src.log_date.isoformat(),
                            source_sheet_id=src.id,
                        )
                        break

        q = (
            s.query(GlobalBasket)
            .filter(GlobalBasket.first_seen_at >= start_dt)
            .filter(GlobalBasket.first_seen_at <= end_dt)
        )
        if batch_id and batch_id.strip():
            q = q.filter(GlobalBasket.batch_id == batch_id.strip())
        baskets = q.order_by(GlobalBasket.first_seen_at.asc()).all()

        basket_ids = [b.id for b in baskets]
        visits_by_basket: dict[int, list[GlobalZoneVisit]] = {bid: [] for bid in basket_ids}
        if basket_ids:
            for v in (
                s.query(GlobalZoneVisit)
                .filter(GlobalZoneVisit.global_basket_id.in_(basket_ids))
                .order_by(GlobalZoneVisit.entry_at.asc(), GlobalZoneVisit.visit_no.asc())
                .all()
            ):
                visits_by_basket.setdefault(v.global_basket_id, []).append(v)

        items = []
        for b in baskets:
            b_visits = visits_by_basket.get(b.id, [])
            is_review = b.tracking_status in {"IDENTITY_HOLD", "LIFO_HOLD"} or bool(b.review_required)
            assoc = batch_map.get(b.batch_id) if b.batch_id else None
            assoc_part_no = assoc["part_no"] if assoc else ""
            assoc_part_name = assoc["part_name"] if assoc else ""
            assoc_params = (assoc.get("recipe_snapshot") or {}).get("params") if (assoc and assoc.get("recipe_snapshot")) else (assoc["params"] if assoc else None)
            if not b.batch_id:
                association_status = "UNASSIGNED"
            elif is_review:
                association_status = "NEEDS REVIEW"
            elif assoc and (assoc_part_no or assoc_part_name):
                association_status = "CONFIRMED"
            else:
                association_status = "UNASSIGNED"

            # If a product filter is active, mark non-matching baskets clearly without comparing them against the wrong recipe
            product_matches = True
            if part_no and part_no.strip():
                product_matches = bool(assoc_part_no and assoc_part_no.lower() == part_no.strip().lower())

            stages = []
            for label, zones, recipe_key in stage_groups:
                matched = [v for v in b_visits if v.zone_id in zones]
                global_limit_s = next((global_limits.get(z) for z in zones if global_limits.get(z) is not None), None)
                recipe_expected_s = (
                    _recipe_min_to_s(assoc_params.get(recipe_key))
                    if (recipe_key and assoc_params and association_status == "CONFIRMED" and product_matches)
                    else None
                )
                if not matched:
                    stages.append(dict(
                        stage=label,
                        zone_id=zones[0],
                        recipe_expected_s=recipe_expected_s,
                        global_limit_s=global_limit_s,
                        actual_s=None,
                        diff_s=None,
                        entry_at=None,
                        exit_at=None,
                        global_status="NOT CONFIGURED" if global_limit_s is None else "INCOMPLETE",
                        status="NEEDS REVIEW" if is_review else ("UNASSIGNED" if association_status == "UNASSIGNED" else "INCOMPLETE"),
                    ))
                    continue

                latest = matched[-1]
                active = latest.exit_at is None
                actual_s = sum(
                    float(v.duration_s) if v.duration_s is not None
                    else max(0.0, (v.exit_at - v.entry_at).total_seconds())
                    for v in matched if v.entry_at and v.exit_at
                ) if not active else None

                global_status = (
                    "NOT CONFIGURED" if global_limit_s is None
                    else "IN PROGRESS" if active
                    else "WITHIN LIMIT" if (actual_s is not None and actual_s <= global_limit_s)
                    else "EXCEEDED LIMIT"
                )
                if is_review:
                    st = "NEEDS REVIEW"
                elif active:
                    st = "IN PROGRESS"
                elif association_status == "UNASSIGNED":
                    st = "UNASSIGNED"
                elif not product_matches:
                    st = "NOT APPLICABLE"
                elif recipe_expected_s is None:
                    st = "NOT CONFIGURED"
                elif actual_s is not None and actual_s <= recipe_expected_s:
                    st = "PASS"
                else:
                    st = "DEVIATION"

                diff_s = round(actual_s - recipe_expected_s, 1) if (actual_s is not None and recipe_expected_s is not None) else None
                stages.append(dict(
                    stage=label,
                    zone_id=latest.zone_id,
                    recipe_expected_s=recipe_expected_s,
                    global_limit_s=global_limit_s,
                    actual_s=round(actual_s, 1) if actual_s is not None else None,
                    diff_s=diff_s,
                    entry_at=latest.entry_at.isoformat(sep=" ", timespec="seconds") if latest.entry_at else None,
                    exit_at=latest.exit_at.isoformat(sep=" ", timespec="seconds") if latest.exit_at else None,
                    global_status=global_status,
                    status=st,
                ))

            pass_cnt = sum(1 for st in stages if st["status"] == "PASS")
            dev_cnt = sum(1 for st in stages if st["status"] == "DEVIATION")
            inc_cnt = sum(1 for st in stages if st["status"] in {"INCOMPLETE", "IN PROGRESS"})
            rev_cnt = sum(1 for st in stages if st["status"] == "NEEDS REVIEW")
            nc_cnt = sum(1 for st in stages if st["status"] in {"NOT CONFIGURED", "UNASSIGNED"})
            if rev_cnt > 0:
                overall = "NEEDS REVIEW"
            elif dev_cnt > 0:
                overall = "NON-COMPLIANT"
            elif inc_cnt > 0:
                overall = "INCOMPLETE"
            elif nc_cnt > 0 or pass_cnt == 0:
                overall = "AWAITING REVIEW"
            else:
                overall = "COMPLIANT"

            items.append(dict(
                batch_id=b.batch_id,
                basket_id=b.basket_id,
                part_no=assoc_part_no or None,
                part_name=assoc_part_name or None,
                association_status=association_status,
                recipe_source_sheet_id=assoc.get("sheet_id") if assoc else None,
                current_zone=b.current_zone,
                tracking_status=b.tracking_status,
                status=b.status,
                first_seen_at=b.first_seen_at.isoformat(sep=" ", timespec="seconds") if b.first_seen_at else None,
                completed_at=b.completed_at.isoformat(sep=" ", timespec="seconds") if b.completed_at else None,
                compliance_summary=dict(
                    overall_status=overall,
                    pass_count=pass_cnt,
                    deviation_count=dev_cnt,
                    incomplete_count=inc_cnt,
                    needs_review_count=rev_cnt,
                    not_configured_count=nc_cnt,
                ),
                stages=stages,
            ))
    return dict(log_date=d.isoformat(), selected_recipe=selected_recipe, global_limits=global_limits, items=items)


# ---------- GET ONE ----------
@router.get("/{sid}")
def get_sheet(sid: int = Path(..., gt=0)):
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
def update_sheet(body: SheetBody, sid: int = Path(..., gt=0)):
    d = _parse_date(body.log_date)
    if not d:
        raise HTTPException(400, "Date is required")
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        old_d = x.data or {}
        if (old_d.get("approval_workflow") or {}).get("status") == "FINAL_APPROVED":
            raise HTTPException(409, "Final approved log sheet is locked and cannot be modified")
        x.log_date, x.shift, x.operator_name = d, _s(body.shift, 10) or "I", _s(body.operator_name, 120)
        x.data = _clean(
            body,
            old_d.get("signatures", {}),
            old_d.get("recipe_snapshot"),
            old_d.get("row_snapshots"),
            old_d.get("approval_workflow"),
            old_d.get("verification"),
        )   # puthu dict assign panrom, so SQLAlchemy change-ah detect pannum
        x.updated_at = utc_now()
        s.flush()
        return _out(x)


# ---------- DIGITAL SIGNATURE ----------
# Peyar + SERVER-oda date/time stamp pannum, so yaaru, eppo sign pannanga nu maatha mudiyaathu
@router.post("/{sid}/sign")
def sign_sheet(body: SignBody, sid: int = Path(..., gt=0), current_user: User = Depends(get_current_user)):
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
        wf = dict(d.get("approval_workflow") or dict(status="DRAFT", history=[]))
        if wf.get("status") == "FINAL_APPROVED":
            raise HTTPException(409, "Final approved log sheet is locked")
        sigs = dict(d.get("signatures") or {})
        now_str = datetime.now().isoformat(sep=" ", timespec="seconds")
        sigs[body.role] = dict(
            name=name,
            signed_at=now_str,
            user_id=current_user.id,
            username=current_user.username,
        )
        d["signatures"] = sigs
        x.data = d
        x.updated_at = utc_now()
        s.flush()
        return _out(x)


@router.post("/{sid}/approve")
def approve_sheet(body: ApprovalActionBody, sid: int = Path(..., gt=0), current_user: User = Depends(get_current_user)):
    valid_roles = [r for r, _ in APPROVAL_FLOW]
    if body.role not in valid_roles:
        raise HTTPException(400, "Unknown approval role")
    role_upper = body.role.upper()
    is_override = bool(body.override)
    override_reason = _s(body.override_reason, 400)
    if is_override:
        if current_user.role != "SUPER_ADMIN":
            raise HTTPException(403, "Only SUPER_ADMIN may perform an approval override")
        if not override_reason:
            raise HTTPException(422, "Override reason is mandatory for SUPER_ADMIN OVERRIDE")

    name = _s(current_user.full_name or current_user.username, 60)
    now_str = datetime.now().isoformat(sep=" ", timespec="seconds")
    role_to_status = dict(APPROVAL_FLOW)
    expected_prev = {
        "operator": {"DRAFT", "RETURNED_FOR_CORRECTION"},
        "line_leader": {"OPERATOR_SIGNED"},
        "section_incharge": {"LINE_LEADER_VERIFIED"},
        "qa": {"SECTION_INCHARGE_APPROVED"},
    }
    with session_scope() as s:
        if not is_override:
            assigned = _get_user_approval_roles(s, current_user.id)
            if role_upper not in assigned:
                raise HTTPException(403, f"User is not assigned the '{role_upper}' approval role")
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        d = dict(x.data or {})
        wf = dict(d.get("approval_workflow") or dict(status="DRAFT", history=[]))
        cur_status = wf.get("status") or "DRAFT"
        if cur_status == "FINAL_APPROVED":
            raise HTTPException(409, "Log sheet is already FINAL_APPROVED")
        if not is_override and cur_status not in expected_prev[body.role]:
            raise HTTPException(
                409,
                f"Cannot approve '{body.role}' while sheet status is '{cur_status}'",
            )
        history = list(wf.get("history") or [])
        sigs = dict(d.get("signatures") or {})
        sigs[body.role] = dict(
            name=name,
            signed_at=now_str,
            user_id=current_user.id,
            username=current_user.username,
            override=is_override,
        )
        history.append(dict(
            action="SUPER_ADMIN OVERRIDE" if is_override else "APPROVED",
            role=body.role,
            original_status=cur_status,
            status=role_to_status[body.role],
            name=name,
            username=current_user.username,
            user_id=current_user.id,
            remarks=_s(body.remarks, 300),
            override_reason=override_reason if is_override else "",
            at=now_str,
        ))
        wf["status"] = role_to_status[body.role]
        wf["history"] = history
        d["signatures"] = sigs
        d["approval_workflow"] = wf
        x.data = d
        x.updated_at = utc_now()
        s.flush()
        return _out(x)


@router.post("/{sid}/reject")
def reject_sheet(body: RejectActionBody, sid: int = Path(..., gt=0), current_user: User = Depends(get_current_user)):
    valid_roles = [r for r, _ in APPROVAL_FLOW]
    if body.role not in valid_roles:
        raise HTTPException(400, "Unknown approval role")
    role_upper = body.role.upper()
    reason = _s(body.reason, 400)
    if not reason:
        raise HTTPException(422, "Rejection reason is mandatory")
    name = _s(current_user.full_name or current_user.username, 60)
    now_str = datetime.now().isoformat(sep=" ", timespec="seconds")
    with session_scope() as s:
        assigned = _get_user_approval_roles(s, current_user.id)
        if current_user.role != "SUPER_ADMIN" and role_upper not in assigned:
            raise HTTPException(403, f"User is not assigned the '{role_upper}' approval role")
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        d = dict(x.data or {})
        wf = dict(d.get("approval_workflow") or dict(status="DRAFT", history=[]))
        if wf.get("status") == "FINAL_APPROVED":
            raise HTTPException(409, "Final approved log sheet cannot be rejected")
        history = list(wf.get("history") or [])
        history.append(dict(
            action="RETURNED_FOR_CORRECTION",
            role=body.role,
            status="RETURNED_FOR_CORRECTION",
            name=name,
            username=current_user.username,
            user_id=current_user.id,
            remarks=reason,
            at=now_str,
        ))
        wf["status"] = "RETURNED_FOR_CORRECTION"
        wf["history"] = history
        d["approval_workflow"] = wf
        x.data = d
        x.updated_at = utc_now()
        s.flush()
        return _out(x)


# ---------- REMOVE SIGNATURE ----------
@router.delete("/{sid}/sign/{role}", dependencies=[Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN"))])
def unsign_sheet(role: str, sid: int = Path(..., gt=0)):
    if role not in SIGN_KEYS:
        raise HTTPException(400, "Unknown signature role")
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        d = dict(x.data or {})
        if (d.get("approval_workflow") or {}).get("status") == "FINAL_APPROVED":
            raise HTTPException(409, "Final approved log sheet is locked and signatures cannot be removed")
        sigs = dict(d.get("signatures") or {})
        sigs.pop(role, None)
        d["signatures"] = sigs
        x.data = d
        s.flush()
        return _out(x)


# ---------- DELETE ----------
@router.delete("/{sid}", dependencies=[Depends(require_roles("USER", "ADMIN", "SUPER_ADMIN"))])
def delete_sheet(sid: int = Path(..., gt=0)):
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        if ((x.data or {}).get("approval_workflow") or {}).get("status") == "FINAL_APPROVED":
            raise HTTPException(409, "Final approved log sheet is locked and cannot be deleted")
        s.delete(x)
    return dict(deleted=sid)


# ---------- EXCEL DOWNLOAD ----------
@router.get("/{sid}/excel")
def excel(sid: int = Path(..., gt=0)):
    with session_scope() as s:
        x = s.get(DigitalLog, sid)
        if not x:
            raise HTTPException(404, "Log sheet not found")
        data = build_log_workbook(_out(x))
        name = f"RCPL_log_sheet_{x.log_date:%Y%m%d}_shift{x.shift}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
