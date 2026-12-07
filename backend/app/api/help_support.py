"""Help & Support: help articles / FAQ (static product documentation) + issue submission and support history.
Ticket visibility: USER = own tickets | ADMIN = own + tickets of users they created | SUPER_ADMIN = all.
Who may answer: ADMIN answers tickets of their own users, SUPER_ADMIN answers everything except never their own review loop."""
from __future__ import annotations
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .auth import get_current_user
from ..core.audit import write_audit
from ..database.models import User
from ..database.models_ext import SupportTicket
from ..database.session import session_scope

router = APIRouter(prefix="/api/help", tags=["help"], dependencies=[Depends(get_current_user)])

ARTICLES = [
    dict(id="start", title="Getting started", body="Sign in with the account created for you. The sidebar shows only the modules your role may use. The green dot at the bottom of the sidebar shows the live WebSocket link to the server."),
    dict(id="zones", title="Setting up tanks (Zone & Tank Setup)", body="Choose a frame from a video or the live camera, select Z1 VIP, Z2 Drain Tank 1, Z3 Drain Tank 2 or Z4 Cold Water Tank, draw a polygon around the area the whole basket occupies and save. Zones are stored per camera together with the frame size."),
    dict(id="video", title="Analysing a recorded video", body="Admins and Super Admins can upload an MP4 (up to 2 GB, sent in 8 MB chunks, resumable), start analysis and watch detection, timers and basket events. Results are saved as sessions, batches and zone visits. Annotated video download is intentionally not provided."),
    dict(id="live", title="Live camera monitoring", body="Enter the RTSP URL in Camera Management (stored on the server, never shown back), press Test, then start a live session. If the camera drops, the system retries and records a camera-gap warning for affected active baskets."),
    dict(id="batch", title="Baskets and batches", body="A Basket ID identifies one physical basket from VIP entry through its tank journey. A Batch ID groups baskets loaded together. Status is ACTIVE, COMPLETED or INCOMPLETE. Last Processed Tank shows the latest recorded tank. Reached Z4 is Yes if the basket entered the final Cold Water Tank, even if it was still inside when the video ended. A basket hidden inside a tank keeps its ID."),
    dict(id="journey", title="Tank journey and warnings", body="The system records basket tank entries, exits, timestamps and process events. Warnings such as long camera gaps or extended hidden periods are recorded as process warnings; they do not change the basket lifecycle status. Check the event history and last processed tank when investigating an issue."),
    dict(id="logsheet", title="Digital Log Sheet", body="The digital version of the paper impregnation log. Sheets are saved per date and shift, can be signed digitally, printed or exported to Excel."),
    dict(id="reports", title="Reports & Analytics", body="Pick a date range and grouping (day, week, month) and optionally a shift. Totals, trend, tank dwell times, shift production and anomalies come from stored records. Export CSV or PDF."),
    dict(id="password", title="Forgot password", body="Use 'Forgot password' on the sign-in page to raise a recovery request. Your Admin (or the Super Admin for Admin accounts) reviews it and sets a new password."),
]
FAQS = [
    dict(q="Why is a machine shown as NOT CONFIGURED?", a="No real PLC/controller adapter has been configured. The system never simulates machine status or telemetry."),
    dict(q="Why can't I see some menu items?", a="Menus follow your role (USER, ADMIN, SUPER_ADMIN). The server also enforces the same rules."),
    dict(q="My login is locked.", a="After several failed sign-ins the account/IP is locked for a few minutes. Wait for the lockout to finish or ask your Admin."),
    dict(q="A basket disappeared for a while.", a="Baskets can be hidden inside a tank. They keep their ID and last recorded tank. Long visibility gaps are recorded as process warnings; check the event history and camera status."),
    dict(q="Can I delete a batch?", a="No. Production records are not deleted through the application. Contact an authorized administrator if a production record needs investigation or correction."),
    dict(q="How do I get a backup?", a="Super Admins use Data Backup & Recovery to create, verify and download backups."),
]


class TicketBody(BaseModel):
    category: Literal["GENERAL", "BUG", "ACCESS", "CAMERA", "MACHINE", "REPORT"] = "GENERAL"
    subject: str = Field(min_length=3, max_length=160)
    message: str = Field(min_length=5, max_length=4000)


class TicketUpdate(BaseModel):
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"]
    response: str = Field(default="", max_length=2000)


def _d(t: SupportTicket) -> dict:
    return dict(id=t.id, username=t.username, category=t.category, subject=t.subject, message=t.message, status=t.status,
                response=t.response, responded_by=t.responded_by, created_at=t.created_at.isoformat(sep=" ", timespec="seconds"),
                updated_at=t.updated_at.isoformat(sep=" ", timespec="seconds") if t.updated_at else None)


def _scope(db, user: User):
    q = db.query(SupportTicket)
    if user.role == "USER":
        return q.filter(SupportTicket.user_id == user.id)
    if user.role == "ADMIN":
        owned = db.query(User.id).filter(User.created_by_user_id == user.id, User.role == "USER")
        return q.filter((SupportTicket.user_id == user.id) | SupportTicket.user_id.in_(owned))
    return q


@router.get("/articles")
def articles():
    return dict(articles=ARTICLES, faqs=FAQS)


@router.post("/tickets", status_code=201)
def create_ticket(body: TicketBody, user: User = Depends(get_current_user)):
    with session_scope() as db:
        t = SupportTicket(user_id=user.id, username=user.username, category=body.category,
                          subject=body.subject.strip(), message=body.message.strip())
        db.add(t)
        db.flush()
        write_audit(db, user, "SUPPORT_TICKET_CREATED", "TICKET", t.id, {"category": body.category})
        return _d(t)


@router.get("/tickets")
def list_tickets(status: str | None = None, limit: int = Query(100, ge=1, le=300), user: User = Depends(get_current_user)):
    with session_scope() as db:
        q = _scope(db, user)
        if status:
            q = q.filter(SupportTicket.status == status)
        return [_d(t) for t in q.order_by(SupportTicket.id.desc()).limit(limit).all()]


@router.patch("/tickets/{tid}")
def update_ticket(tid: int, body: TicketUpdate, user: User = Depends(get_current_user)):
    if user.role == "USER":
        raise HTTPException(403, "Permission denied")
    with session_scope() as db:
        t = _scope(db, user).filter(SupportTicket.id == tid).first()
        if t is None:
            raise HTTPException(404, "Ticket not found")
        if t.user_id == user.id and user.role == "ADMIN":
            raise HTTPException(403, "Your own tickets are answered by the Super Admin")
        t.status, t.response, t.responded_by = body.status, body.response.strip(), user.username
        write_audit(db, user, "SUPPORT_TICKET_UPDATED", "TICKET", t.id, {"status": body.status})
        return _d(t)
