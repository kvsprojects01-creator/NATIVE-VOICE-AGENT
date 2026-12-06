"""Bulk calling campaigns and their contacts."""
import csv
import io
import re
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func

from .. import analytics
from ..models import Call, Campaign, Contact, ContactList, Employee, ScheduledCall, utcnow
from ..security import Ctx, current
from ..services import DAYS, calls_out, campaign_counts, campaign_out, contact_out, within_calling_hours
from ..events import hub
from ..util import aware, normalize_phone, owned, row

router = APIRouter(tags=["campaigns"])
MAX_CONTACTS_PER_UPLOAD = 50000
_WINDOW = re.compile(r"^\d{2}:\d{2}-\d{2}:\d{2}$")
DEFAULT_WINDOW = "09:00-21:00"  # applied when the client omits calling_window; explicit null = any time


class Settings(BaseModel):
    model_config = ConfigDict(extra="ignore")
    calling_window: str | None = None
    timezone: str | None = None
    calling_days: list[str] | None = None
    concurrency: int | None = Field(default=None, ge=1, le=50)
    retry_enabled: bool | None = None
    max_attempts: int | None = Field(default=None, ge=1, le=10)
    retry_gap_min: int | None = Field(default=None, ge=1, le=7 * 24 * 60)
    scheduled_at: datetime | None = None

    @field_validator("calling_window")
    @classmethod
    def _window(cls, v):
        if v is None or v == "":
            return None
        v = v.replace(" ", "")
        if not _WINDOW.match(v):
            raise ValueError("calling_window must be HH:MM-HH:MM")
        for part in v.split("-"):
            h, m = map(int, part.split(":"))
            if h > 23 or m > 59:
                raise ValueError("calling_window has an invalid time")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v:
            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("unknown timezone")
        return v

    @field_validator("calling_days")
    @classmethod
    def _days(cls, v):
        if v is not None:
            v = [d.lower()[:3] for d in v]
            if not v or any(d not in DAYS for d in v):
                raise ValueError(f"calling_days must be from {DAYS}")
        return v


class CampaignIn(Settings):
    name: str = Field(min_length=1, max_length=200)
    employee_id: str
    contacts: list[dict] = []


class CampaignPatch(Settings):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    employee_id: str | None = None


def _apply_settings(c: Campaign, s: Settings, fields_set: set[str]):
    for k in Settings.model_fields:
        if k in fields_set:
            setattr(c, k, getattr(s, k))


def _emit(c: Campaign):
    hub.publish(c.workspace_id, "campaign.updated", {"id": c.id, "status": c.status, "paused_reason": c.paused_reason})


def _camp(ctx: Ctx, camp_id: str) -> Campaign:
    return owned(ctx.db, Campaign, camp_id, ctx.ws.id)


def _out(ctx, c):
    emp = ctx.db.get(Employee, c.employee_id)
    return campaign_out(ctx.db, c, emp.name if emp else None)


# ---------------------------------------------------------------- contacts parsing
def parse_contacts(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """Normalise phones, de-duplicate within the upload. Returns (valid, rejected)."""
    valid, rejected, seen = [], [], set()
    for i, raw in enumerate(items):
        if not isinstance(raw, dict):
            rejected.append({"row": i + 1, "error": "not an object"})
            continue
        item = {str(k).strip().lower(): v for k, v in raw.items() if k is not None}
        nested = item.get("vars")
        if isinstance(nested, dict):  # the UI sends {phone, name, vars: {...}}; flatten it like CSV columns
            item.pop("vars")
            item = {**{str(k).strip().lower(): v for k, v in nested.items() if k is not None}, **item}
        ph = item.pop("phone", None) or item.pop("mobile", None) or item.pop("phone_number", None) or item.pop("number", None)
        try:
            phone = normalize_phone(ph)
        except ValueError as e:
            rejected.append({"row": i + 1, "error": str(e)})
            continue
        if phone in seen:
            rejected.append({"row": i + 1, "error": "duplicate in upload", "phone": phone})
            continue
        seen.add(phone)
        name = str(item.pop("name", "") or "")[:200]
        vars_ = {k: str(v)[:500] for k, v in item.items() if v not in (None, "") and k}
        valid.append({"phone": phone, "name": name, "vars": vars_})
    return valid, rejected


def _add_contacts(ctx, c: Campaign, items: list[dict]) -> dict:
    if len(items) > MAX_CONTACTS_PER_UPLOAD:
        raise HTTPException(413, f"max {MAX_CONTACTS_PER_UPLOAD} contacts per upload")
    valid, rejected = parse_contacts(items)
    existing = {p for (p,) in ctx.db.query(Contact.phone).filter_by(campaign_id=c.id)}
    added = 0
    for v in valid:
        if v["phone"] in existing:
            rejected.append({"phone": v["phone"], "error": "already in campaign"})
            continue
        ctx.db.add(Contact(campaign_id=c.id, workspace_id=c.workspace_id, **v))
        added += 1
    ctx.db.commit()
    return {"added": added, "skipped_duplicates": sum(1 for r in rejected if "duplicate" in r["error"]
                                                       or "already" in r["error"]),
            "rejected": rejected[:200], "rejected_count": len(rejected)}


# ---------------------------------------------------------------- CRUD
@router.get("/campaigns")
def list_campaigns(employee_id: str | None = None, status: str | None = None, ctx: Ctx = Depends(current)):
    q = ctx.db.query(Campaign).filter_by(workspace_id=ctx.ws.id)
    if employee_id:
        q = q.filter_by(employee_id=employee_id)
    if status:
        q = q.filter_by(status=status)
    names = dict(ctx.db.query(Employee.id, Employee.name).filter_by(workspace_id=ctx.ws.id).all())
    return [campaign_out(ctx.db, c, names.get(c.employee_id)) for c in q.order_by(Campaign.created_at.desc())]


@router.post("/campaigns", status_code=201)
def create_campaign(body: CampaignIn, ctx: Ctx = Depends(current)):
    emp = owned(ctx.db, Employee, body.employee_id, ctx.ws.id)
    if emp.status == "archived":
        raise HTTPException(409, "Employee is archived")
    c = Campaign(workspace_id=ctx.ws.id, employee_id=emp.id, name=body.name, calling_window=DEFAULT_WINDOW)
    _apply_settings(c, body, body.model_fields_set)
    ctx.db.add(c)
    ctx.db.commit()
    import_summary = _add_contacts(ctx, c, body.contacts) if body.contacts else None
    return {**_out(ctx, c), "import_summary": import_summary}


@router.get("/campaigns/{camp_id}")
def get_campaign(camp_id: str, ctx: Ctx = Depends(current)):
    return _out(ctx, _camp(ctx, camp_id))


@router.patch("/campaigns/{camp_id}")
def patch_campaign(camp_id: str, body: CampaignPatch, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    if c.status in ("completed", "cancelled"):
        raise HTTPException(409, f"Campaign is {c.status}")
    if body.name:
        c.name = body.name
    if body.employee_id:
        if c.status == "running":
            raise HTTPException(409, "Pause the campaign before changing its employee")
        c.employee_id = owned(ctx.db, Employee, body.employee_id, ctx.ws.id).id
    _apply_settings(c, body, body.model_fields_set)
    ctx.db.commit()
    _emit(c)
    return _out(ctx, c)


@router.get("/campaigns/{camp_id}/settings")
def get_settings(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    return {k: row(c)[k] for k in Settings.model_fields}


@router.put("/campaigns/{camp_id}/settings")
def put_settings(camp_id: str, body: Settings, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    _apply_settings(c, body, body.model_fields_set)
    ctx.db.commit()
    return {k: row(c)[k] for k in Settings.model_fields}


@router.delete("/campaigns/{camp_id}", status_code=204)
def delete_campaign(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    if c.status == "running" or ctx.db.query(Contact).filter_by(campaign_id=c.id, status="calling").count():
        raise HTTPException(409, "Stop the campaign before deleting it")
    ctx.db.query(ScheduledCall).filter_by(campaign_id=c.id, status="pending").update({"status": "cancelled"})
    ctx.db.delete(c)
    ctx.db.commit()


# ---------------------------------------------------------------- lifecycle
def _set_status(ctx, c, status, allowed_from, reason=None):
    if c.status not in allowed_from:
        raise HTTPException(409, f"Cannot move campaign from {c.status} to {status}")
    c.status, c.paused_reason = status, reason
    ctx.db.commit()
    _emit(c)
    return _out(ctx, c)


@router.post("/campaigns/{camp_id}/launch")
def launch(camp_id: str, body: dict | None = None, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    emp = ctx.db.get(Employee, c.employee_id)
    if not emp or emp.status == "archived":
        raise HTTPException(409, "Campaign employee is unavailable")
    if ctx.db.query(Contact).filter_by(campaign_id=c.id).count() == 0:
        raise HTTPException(409, "Add contacts before launching")
    if ctx.ws.balance_paise <= 0:
        raise HTTPException(402, "Insufficient credits")
    sched = (body or {}).get("scheduled_at")
    if sched:
        c.scheduled_at = Settings(scheduled_at=sched).scheduled_at
    target = "scheduled" if c.scheduled_at and aware(c.scheduled_at) > utcnow() else "running"
    if target == "running":
        c.launched_at = utcnow()
    analytics.capture(ctx.user.id, "campaign_launched", {"campaign_id": c.id})
    return _set_status(ctx, c, target, ("draft", "scheduled"))


@router.post("/campaigns/{camp_id}/pause")
def pause(camp_id: str, ctx: Ctx = Depends(current)):
    return _set_status(ctx, _camp(ctx, camp_id), "paused", ("running", "scheduled"), "user")


@router.post("/campaigns/{camp_id}/resume")
def resume(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    if ctx.ws.balance_paise <= 0:
        raise HTTPException(402, "Insufficient credits")
    return _set_status(ctx, c, "running", ("paused",))


@router.post("/campaigns/{camp_id}/cancel")
def cancel(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    ctx.db.query(Contact).filter(Contact.campaign_id == c.id, Contact.status.in_(["pending", "retry"])).update(
        {"status": "cancelled"}, synchronize_session=False)
    ctx.db.query(ScheduledCall).filter_by(campaign_id=c.id, status="pending").update({"status": "cancelled"})
    return _set_status(ctx, c, "cancelled", ("draft", "scheduled", "running", "paused"))


@router.post("/campaigns/{camp_id}/cancel-callbacks")
def cancel_callbacks(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    n = ctx.db.query(ScheduledCall).filter_by(campaign_id=c.id, source="callback", status="pending").update(
        {"status": "cancelled"})
    ctx.db.commit()
    return {"cancelled": n}


def _reopen(ctx, c):
    if c.status == "completed":
        c.status, c.completed_at = "paused", None
        c.paused_reason = "reopened"


@router.post("/campaigns/{camp_id}/retry-exhausted")
def retry_exhausted(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    n = ctx.db.query(Contact).filter_by(campaign_id=c.id, status="exhausted").update(
        {"status": "pending", "attempts": 0, "next_attempt_at": None})
    if n:
        _reopen(ctx, c)
    ctx.db.commit()
    _emit(c)
    return {"requeued": n, **_out(ctx, c)}


@router.post("/campaigns/{camp_id}/restore-not-called")
def restore_not_called(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    n = ctx.db.query(Contact).filter_by(campaign_id=c.id, status="cancelled", attempts=0).update({"status": "pending"})
    if n and c.status == "cancelled":
        c.status, c.paused_reason = "paused", "restored"
    elif n:
        _reopen(ctx, c)
    ctx.db.commit()
    _emit(c)
    return {"restored": n, **_out(ctx, c)}


@router.post("/campaigns/{camp_id}/save-as-list", status_code=201)
def save_as_list(camp_id: str, body: dict, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    name = str(body.get("name") or f"{c.name} contacts")[:200]
    contacts = [{"phone": ct.phone, "name": ct.name, **ct.vars} for ct in ctx.db.query(Contact).filter_by(campaign_id=c.id)]
    cl = ContactList(workspace_id=ctx.ws.id, name=name, contacts=contacts)
    ctx.db.add(cl)
    ctx.db.commit()
    return {"id": cl.id, "name": cl.name, "count": len(contacts), "created_at": row(cl)["created_at"]}


# ---------------------------------------------------------------- contacts
@router.post("/campaigns/{camp_id}/contacts")
async def upload_contacts(camp_id: str, request: Request, ctx: Ctx = Depends(current)):
    """JSON {contacts:[...]} or [...], text/csv body, or multipart with a `file` CSV."""
    c = _camp(ctx, camp_id)
    if c.status in ("completed", "cancelled"):
        raise HTTPException(409, f"Campaign is {c.status}")
    ctype = request.headers.get("content-type", "")
    if "multipart/form-data" in ctype:
        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise HTTPException(422, "multipart upload needs a `file` field")
        raw = await f.read(20 * 1024 * 1024 + 1)
        items = _csv_rows(raw)
    elif "text/csv" in ctype or "text/plain" in ctype:
        items = _csv_rows(await request.body())
    else:
        try:
            data = await request.json()
        except ValueError:
            raise HTTPException(422, "body must be JSON or CSV")
        items = data.get("contacts") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise HTTPException(422, "contacts must be a list")
    return _add_contacts(ctx, c, items)


def _csv_rows(raw: bytes) -> list[dict]:
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(413, "CSV too large (20 MB max)")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "CSV must be UTF-8")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or not any(h and h.strip().lower() in ("phone", "mobile", "phone_number", "number")
                                        for h in reader.fieldnames):
        raise HTTPException(422, "CSV needs a phone column")
    return list(reader)


@router.get("/campaigns/{camp_id}/contacts")
def list_contacts(camp_id: str, limit: int = Query(500, ge=1, le=5000), offset: int = Query(0, ge=0),
                  after_id: str | None = None, without_call: bool = False, bucket: str | None = None,
                  status: str | None = None, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    q = ctx.db.query(Contact).filter_by(campaign_id=c.id)
    if after_id:
        q = q.filter(Contact.id > after_id)
    if without_call:
        q = q.filter(Contact.attempts == 0)
    st = status or bucket
    if st:
        q = q.filter(Contact.status.in_(st.split(",")))
    return [contact_out(ct) for ct in q.order_by(Contact.id).offset(offset).limit(limit)]


def _contact(ctx, c, contact_id) -> Contact:
    ct = ctx.db.get(Contact, contact_id)
    if not ct or ct.campaign_id != c.id:
        raise HTTPException(404, "Contact not found")
    return ct


def _requeue(ct: Contact, priority: int = 0):
    if ct.status == "calling":
        raise HTTPException(409, "Contact is on a call right now")
    ct.status, ct.next_attempt_at, ct.priority = "pending", None, priority


@router.post("/campaigns/{camp_id}/contacts/{contact_id}/call-now")
def contact_call_now(camp_id: str, contact_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    ct = _contact(ctx, c, contact_id)
    _requeue(ct, priority=100)
    if c.status in ("paused", "draft", "completed"):
        c.status, c.paused_reason = "running", None
        c.launched_at = c.launched_at or utcnow()
    ctx.db.commit()
    _emit(c)
    return contact_out(ct)


@router.post("/campaigns/{camp_id}/contacts/{contact_id}/retry")
def contact_retry(camp_id: str, contact_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    ct = _contact(ctx, c, contact_id)
    _requeue(ct)
    _reopen(ctx, c)
    ctx.db.commit()
    return contact_out(ct)


@router.post("/campaigns/{camp_id}/contacts/{contact_id}/cancel")
def contact_cancel(camp_id: str, contact_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    ct = _contact(ctx, c, contact_id)
    if ct.status in ("pending", "retry"):
        ct.status = "cancelled"
    ctx.db.commit()
    return contact_out(ct)


class BulkAction(BaseModel):
    action: Literal["call_now", "retry", "cancel", "delete"]
    contact_ids: list[str] = Field(max_length=10000)


@router.post("/campaigns/{camp_id}/contacts/bulk-action")
def bulk_action(camp_id: str, body: BulkAction, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    done, skipped = 0, 0
    for ct in ctx.db.query(Contact).filter(Contact.campaign_id == c.id, Contact.id.in_(body.contact_ids)):
        if ct.status == "calling":
            skipped += 1
            continue
        if body.action == "cancel":
            if ct.status not in ("pending", "retry"):
                skipped += 1
                continue
            ct.status = "cancelled"
        elif body.action == "delete":
            ctx.db.delete(ct)
        else:
            _requeue(ct, 100 if body.action == "call_now" else 0)
        done += 1
    if body.action in ("call_now", "retry") and done:
        _reopen(ctx, c)
    ctx.db.commit()
    return {"updated": done, "skipped": skipped}


@router.get("/campaigns/{camp_id}/contacts.csv")
def export_contacts(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    contacts = ctx.db.query(Contact).filter_by(campaign_id=c.id).order_by(Contact.created_at).all()
    var_keys = sorted({k for ct in contacts for k in ct.vars})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["phone", "name", "status", "attempts", "last_outcome", *var_keys])
    for ct in contacts:
        w.writerow([ct.phone, _csv_safe(ct.name), ct.status, ct.attempts, ct.last_outcome or "",
                    *[_csv_safe(ct.vars.get(k, "")) for k in var_keys]])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="campaign-contacts.csv"'})


def _csv_safe(v) -> str:
    """Neutralise spreadsheet formula injection in user-supplied cells."""
    s = str(v or "")
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


# ---------------------------------------------------------------- analytics / live
@router.get("/campaigns/{camp_id}/analytics")
def campaign_analytics(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    calls = ctx.db.query(Call).filter_by(campaign_id=c.id, status="completed").all()
    tz = ZoneInfo(c.timezone or "Asia/Kolkata")
    by_hour, by_attempt, by_outcome = {}, {}, {}
    for cl in calls:
        h = aware(cl.created_at).astimezone(tz).hour
        by_hour.setdefault(h, {"calls": 0, "connected": 0})
        by_hour[h]["calls"] += 1
        connected = cl.outcome in ("interested", "callback", "not_interested")
        by_hour[h]["connected"] += connected
        by_attempt.setdefault(cl.attempt, {"calls": 0, "connected": 0})
        by_attempt[cl.attempt]["calls"] += 1
        by_attempt[cl.attempt]["connected"] += connected
        by_outcome[cl.outcome] = by_outcome.get(cl.outcome, 0) + 1
    counts = campaign_counts(ctx.db, c.id)
    connected_calls = [cl for cl in calls if cl.duration_s > 0]
    best = max(by_hour.items(), key=lambda kv: kv[1]["connected"] / kv[1]["calls"], default=(None, None))[0]
    return {
        **counts, "by_outcome": by_outcome,
        "by_hour": [{"hour": h, **v} for h, v in sorted(by_hour.items())],
        "by_attempt": [{"attempt": a, **v} for a, v in sorted(by_attempt.items())],
        "avg_duration_s": round(sum(cl.duration_s for cl in connected_calls) / len(connected_calls), 1)
        if connected_calls else 0,
        "cost_per_connected_inr": round(counts["spend_inr"] / counts["connected"], 2) if counts["connected"] else None,
        "cost_per_qualified_inr": round(counts["spend_inr"] / counts["qualified_people"], 2)
        if counts["qualified_people"] else None,
        "best_hour": best,
    }


@router.get("/campaigns/{camp_id}/live")
def campaign_live(camp_id: str, ctx: Ctx = Depends(current)):
    c = _camp(ctx, camp_id)
    live = ctx.db.query(Call).filter(Call.campaign_id == c.id, Call.status.in_(["queued", "ringing", "in_progress"]))
    in_hours = within_calling_hours(c.calling_window, c.timezone, c.calling_days)
    nxt = ctx.db.query(func.min(Contact.next_attempt_at)).filter_by(campaign_id=c.id, status="retry").scalar()
    return {"status": c.status, "paused_reason": c.paused_reason, "calls": calls_out(ctx.db, live.all()),
            "dialing_now": live.count(), "concurrency": c.concurrency, "within_calling_hours": in_hours,
            "can_start_now": c.status == "running" and in_hours and ctx.ws.balance_paise > 0,
            "next_retry_at": row(Contact(next_attempt_at=nxt))["next_attempt_at"] if nxt else None,
            **campaign_counts(ctx.db, c.id)}


# ---------------------------------------------------------------- contact lists
@router.get("/contact-lists")
def list_lists(ctx: Ctx = Depends(current)):
    return [{"id": l.id, "name": l.name, "count": len(l.contacts), "created_at": row(l)["created_at"]}
            for l in ctx.db.query(ContactList).filter_by(workspace_id=ctx.ws.id).order_by(ContactList.created_at.desc())]


@router.post("/contact-lists", status_code=201)
def create_list(body: dict, ctx: Ctx = Depends(current)):
    valid, rejected = parse_contacts(body.get("contacts") or [])
    cl = ContactList(workspace_id=ctx.ws.id, name=str(body.get("name") or "Contact list")[:200],
                     contacts=[{"phone": v["phone"], "name": v["name"], **v["vars"]} for v in valid])
    ctx.db.add(cl)
    ctx.db.commit()
    return {**row(cl, exclude=("workspace_id",)), "count": len(cl.contacts), "rejected_count": len(rejected)}


@router.get("/contact-lists/{list_id}")
def get_list(list_id: str, ctx: Ctx = Depends(current)):
    cl = owned(ctx.db, ContactList, list_id, ctx.ws.id)
    return {**row(cl, exclude=("workspace_id",)), "count": len(cl.contacts)}


@router.delete("/contact-lists/{list_id}", status_code=204)
def delete_list(list_id: str, ctx: Ctx = Depends(current)):
    ctx.db.delete(owned(ctx.db, ContactList, list_id, ctx.ws.id))
    ctx.db.commit()
