"""Leads: people the AI has spoken to (or will), with captured fields and notes."""
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_

from ..events import hub
from ..models import Employee, Lead, LeadNote, utcnow
from ..security import Ctx, current
from ..services import lead_out
from ..util import csv_list, owned, row

router = APIRouter(prefix="/leads", tags=["leads"])


def _filtered(ctx: Ctx, campaign=None, campaign_id=None, employee=None, employee_id=None, outcome=None,
              outcomes=None, status=None, source=None, priority=None, view=None, captured=None, q=None, unread=None):
    qy = ctx.db.query(Lead).filter(Lead.workspace_id == ctx.ws.id)
    if campaign or campaign_id:
        qy = qy.filter(Lead.campaign_id == (campaign or campaign_id))
    if employee or employee_id:
        qy = qy.filter(Lead.employee_id.in_(csv_list(employee or employee_id)))
    if outcome or outcomes:
        qy = qy.filter(Lead.outcome.in_(csv_list(outcome or outcomes)))
    if status:
        qy = qy.filter(Lead.status.in_(csv_list(status)))
    if source:
        qy = qy.filter(Lead.source.in_(csv_list(source)))
    if priority:
        qy = qy.filter(Lead.priority.in_(csv_list(priority)))
    if view == "priority":  # hot leads and pending callbacks that nobody has followed up yet
        qy = qy.filter(or_(Lead.priority == "hot", Lead.outcome == "callback"), Lead.marked_called_at.is_(None))
    if unread in ("true", "1"):
        qy = qy.filter(Lead.read_at.is_(None))
    if q:
        like = f"%{q.strip()}%"
        qy = qy.filter(or_(Lead.name.ilike(like), Lead.phone.ilike(like), Lead.summary.ilike(like)))
    if captured:
        try:
            want = json.loads(captured)
        except ValueError:
            want = {captured: None}  # bare key: "has this field captured"
        if not isinstance(want, dict):
            raise HTTPException(422, "captured must be a JSON object or a field key")
        for k, v in want.items():
            path = f'$."{str(k).replace(chr(34), "")}"'
            qy = qy.filter(func.json_extract(Lead.captured, path).isnot(None) if v is None
                           else func.json_extract(Lead.captured, path) == v)
    return qy


def _filters(campaign: str | None = None, campaign_id: str | None = None, employee: str | None = None,
             employee_id: str | None = None, outcome: str | None = None, outcomes: str | None = None,
             status: str | None = None, source: str | None = None, priority: str | None = None,
             view: str | None = None, captured: str | None = None, q: str | None = None, unread: str | None = None):
    return dict(locals())


def _names(ctx):
    return dict(ctx.db.query(Employee.id, Employee.name).filter_by(workspace_id=ctx.ws.id).all())


@router.get("")
def list_leads(f: dict = Depends(_filters), limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
               ctx: Ctx = Depends(current)):
    names = _names(ctx)
    leads = _filtered(ctx, **f).order_by(Lead.updated_at.desc(), Lead.id).offset(offset).limit(limit).all()
    return [lead_out(l, names.get(l.employee_id)) for l in leads]


@router.get("/summary")
def summary(f: dict = Depends(_filters), ctx: Ctx = Depends(current)):
    qy = _filtered(ctx, **f)
    by_status = dict(qy.with_entities(Lead.status, func.count()).group_by(Lead.status).all())
    by_outcome = dict(qy.with_entities(Lead.outcome, func.count()).group_by(Lead.outcome).all())
    return {"total": sum(by_status.values()), "by_status": by_status,
            "by_outcome": {k or "pending": v for k, v in by_outcome.items()},
            "hot": qy.filter(Lead.priority == "hot").count(),
            "callbacks": qy.filter(Lead.outcome == "callback", Lead.marked_called_at.is_(None)).count(),
            "unread": qy.filter(Lead.read_at.is_(None)).count(),
            "priority": _filtered(ctx, **{**f, "view": "priority"}).count()}


@router.get("/breakdown")
def breakdown(by: str = "outcome", f: dict = Depends(_filters), ctx: Ctx = Depends(current)):
    qy = _filtered(ctx, **f)
    if by in ("outcome", "status", "source", "priority", "employee_id", "campaign_id"):
        col = getattr(Lead, by)
        rows = qy.with_entities(col, func.count()).group_by(col).all()
    elif by.startswith("captured."):
        col = func.json_extract(Lead.captured, f'$."{by[9:].replace(chr(34), "")}"')
        rows = qy.with_entities(col, func.count()).group_by(col).all()
    else:
        raise HTTPException(422, "by must be outcome|status|source|priority|employee_id|campaign_id|captured.<key>")
    return {"by": by, "rows": [{"value": v, "count": n} for v, n in sorted(rows, key=lambda r: -r[1])]}


@router.get("/fields")
def fields(employee_ids: str | None = None, employee_id: str | None = None, ctx: Ctx = Depends(current)):
    """Captured-variable and pre-call field keys available for filters/columns."""
    ids = csv_list(employee_ids or employee_id)
    emps = ctx.db.query(Employee).filter_by(workspace_id=ctx.ws.id)
    if ids:
        emps = emps.filter(Employee.id.in_(ids))
    out = {}
    for e in emps:
        for v in e.variables or []:
            out.setdefault(v["key"], {"key": v["key"], "label": v.get("label") or v["key"], "source": "captured",
                                      "value_type": v.get("value_type", "text")})
        for v in (e.config or {}).get("pre_variables", []):
            out.setdefault(v["key"], {"key": v["key"], "label": v.get("label") or v["key"], "source": "pre_call",
                                      "value_type": v.get("value_type", "text")})
    leads = ctx.db.query(Lead.captured, Lead.fields).filter(Lead.workspace_id == ctx.ws.id)
    if ids:
        leads = leads.filter(Lead.employee_id.in_(ids))
    for cap, flds in leads.order_by(Lead.updated_at.desc()).limit(500):
        for k in cap or {}:
            out.setdefault(k, {"key": k, "label": k, "source": "captured", "value_type": "text"})
        for k in flds or {}:
            out.setdefault(k, {"key": k, "label": k, "source": "pre_call", "value_type": "text"})
    return list(out.values())


# ---------------------------------------------------------------- notes
@router.get("/notes")
def list_notes(lead_id: str | None = None, ctx: Ctx = Depends(current)):
    qy = ctx.db.query(LeadNote).filter_by(workspace_id=ctx.ws.id)
    if lead_id:
        qy = qy.filter_by(lead_id=lead_id)
    return [row(n, exclude=("workspace_id",)) for n in qy.order_by(LeadNote.created_at.desc()).limit(500)]


class NoteIn(BaseModel):
    lead_id: str
    text: str = Field(min_length=1, max_length=5000)


@router.post("/notes", status_code=201)
def add_note(body: NoteIn, ctx: Ctx = Depends(current)):
    owned(ctx.db, Lead, body.lead_id, ctx.ws.id)
    n = LeadNote(workspace_id=ctx.ws.id, lead_id=body.lead_id, text=body.text.strip())
    ctx.db.add(n)
    ctx.db.commit()
    return row(n, exclude=("workspace_id",))


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: str, ctx: Ctx = Depends(current)):
    ctx.db.delete(owned(ctx.db, LeadNote, note_id, ctx.ws.id))
    ctx.db.commit()


# ---------------------------------------------------------------- single lead
class LeadPatch(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=200)
    status: Literal["new", "contacted", "qualified", "won", "lost"] | None = None
    priority: Literal["hot", "normal", "low"] | None = None
    outcome: Literal["interested", "callback", "not_interested", "no_answer", "busy"] | None = None
    captured: dict | None = None
    read: bool | None = None


@router.get("/{lead_id}")
def get_lead(lead_id: str, ctx: Ctx = Depends(current)):
    l = owned(ctx.db, Lead, lead_id, ctx.ws.id)
    return lead_out(l, _names(ctx).get(l.employee_id))


@router.patch("/{lead_id}")
def patch_lead(lead_id: str, body: LeadPatch, ctx: Ctx = Depends(current)):
    l = owned(ctx.db, Lead, lead_id, ctx.ws.id)
    data = body.model_dump(exclude_unset=True)
    if "read" in data:
        l.read_at = utcnow() if data.pop("read") else None
    if "captured" in data:
        l.captured = {**(l.captured or {}), **(data.pop("captured") or {})}
    for k, v in data.items():
        if v is not None:
            setattr(l, k, v)
    ctx.db.commit()
    hub.publish(ctx.ws.id, "lead.updated", {"id": l.id, "status": l.status, "outcome": l.outcome})
    return lead_out(l, _names(ctx).get(l.employee_id))


@router.post("/{lead_id}/mark-called")
def mark_called(lead_id: str, body: dict | None = None, ctx: Ctx = Depends(current)):
    """The owner followed up by hand; `called: false` undoes it."""
    l = owned(ctx.db, Lead, lead_id, ctx.ws.id)
    l.marked_called_at = None if (body or {}).get("called") is False else utcnow()
    ctx.db.commit()
    hub.publish(ctx.ws.id, "lead.updated", {"id": l.id, "is_called": l.marked_called_at is not None})
    return lead_out(l, _names(ctx).get(l.employee_id))
