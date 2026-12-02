"""Call log, detail, live calls, redial, CSV export and recordings."""
import csv
import io
import json
import math
import struct
import wave
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Query as SAQuery

from ..db import get_db
from ..models import Call, Employee, Lead, ScheduledCall, utcnow
from ..security import Ctx, current, decode_token
from ..services import calls_out
from ..util import csv_list, inr, iso, owned, row

router = APIRouter(prefix="/calls", tags=["calls"])
CONNECTED = ("interested", "callback", "not_interested")


def _date(v: str | None, end: bool = False) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"bad date {v!r}")
    return d + timedelta(days=1) if end and len(v) == 10 else d


def filtered(ctx: Ctx, *, employee_id=None, employee_ids=None, campaign_id=None, campaign_ids=None, outcomes=None,
             sources=None, direction=None, has_recording=None, ended_by=None, date_from=None, date_to=None,
             min_duration_s=None, max_duration_s=None, min_credits=None, max_credits=None, q=None,
             captured=None, status=None) -> SAQuery:
    qy = ctx.db.query(Call).filter(Call.workspace_id == ctx.ws.id)
    emp_ids = csv_list(employee_ids) + ([employee_id] if employee_id else [])
    camp_ids = csv_list(campaign_ids) + ([campaign_id] if campaign_id else [])
    if emp_ids:
        qy = qy.filter(Call.employee_id.in_(emp_ids))
    if camp_ids:
        qy = qy.filter(Call.campaign_id.in_(camp_ids))
    if outcomes:
        qy = qy.filter(Call.outcome.in_(csv_list(outcomes)))
    if sources:
        qy = qy.filter(Call.source.in_(csv_list(sources)))
    if direction:
        qy = qy.filter(Call.direction == direction)
    if status:
        qy = qy.filter(Call.status.in_(csv_list(status)))
    if has_recording in ("true", "yes", "1"):
        qy = qy.filter(Call.duration_s > 0)
    elif has_recording in ("false", "no", "0"):
        qy = qy.filter(Call.duration_s == 0)
    if ended_by:
        qy = qy.filter(Call.ended_by == ended_by)
    if (d := _date(date_from)) is not None:
        qy = qy.filter(Call.created_at >= d)
    if (d := _date(date_to, end=True)) is not None:
        qy = qy.filter(Call.created_at < d)
    if min_duration_s is not None:
        qy = qy.filter(Call.duration_s >= min_duration_s)
    if max_duration_s is not None:
        qy = qy.filter(Call.duration_s <= max_duration_s)
    if min_credits is not None:
        qy = qy.filter(Call.cost_paise >= round(min_credits * 100))
    if max_credits is not None:
        qy = qy.filter(Call.cost_paise <= round(max_credits * 100))
    if q:
        like = f"%{q.strip()}%"
        lead_ids = ctx.db.query(Lead.id).filter(Lead.workspace_id == ctx.ws.id, Lead.name.ilike(like))
        qy = qy.filter(or_(Call.to_number.ilike(like), Call.from_number.ilike(like), Call.summary.ilike(like),
                           Call.lead_id.in_(lead_ids)))
    if captured:
        try:
            want = json.loads(captured)
        except ValueError:
            raise HTTPException(422, "captured must be a JSON object")
        if not isinstance(want, dict):
            raise HTTPException(422, "captured must be a JSON object")
        for k, v in want.items():
            qy = qy.filter(func.json_extract(Call.captured, f'$."{k.replace(chr(34), "")}"') == v)
    return qy


SORTS = {"created_at": Call.created_at, "duration_s": Call.duration_s, "cost": Call.cost_paise,
         "credits": Call.cost_paise, "outcome": Call.outcome}


def _common(employee_id: str | None = None, employee_ids: str | None = None, campaign_id: str | None = None,
            campaign_ids: str | None = None, outcomes: str | None = None, sources: str | None = None,
            direction: str | None = None, has_recording: str | None = None, ended_by: str | None = None,
            date_from: str | None = None, date_to: str | None = None, min_duration_s: int | None = None,
            max_duration_s: int | None = None, min_credits: float | None = None, max_credits: float | None = None,
            q: str | None = None, captured: str | None = None, status: str | None = None):
    return {k: v for k, v in locals().items()}


@router.get("")
def list_calls(f: dict = Depends(_common), limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0),
               sort_by: str = "created_at", sort_desc: bool = True, ctx: Ctx = Depends(current)):
    col = SORTS.get(sort_by, Call.created_at)
    qy = filtered(ctx, **f).order_by(col.desc() if sort_desc else col.asc(), Call.id)
    return calls_out(ctx.db, qy.offset(offset).limit(limit).all())


@router.get("/summary")
def summary(f: dict = Depends(_common), ctx: Ctx = Depends(current)):
    qy = filtered(ctx, **f).filter(Call.status == "completed")
    total, secs, cost = qy.with_entities(func.count(Call.id), func.coalesce(func.sum(Call.duration_s), 0),
                                         func.coalesce(func.sum(Call.cost_paise), 0)).one()
    by_outcome = dict(qy.with_entities(Call.outcome, func.count()).group_by(Call.outcome).all())
    connected = sum(by_outcome.get(o, 0) for o in CONNECTED)
    return {"total_calls": total, "total_minutes": round(secs / 60, 1), "total_cost_inr": inr(cost),
            "connected": connected, "connect_rate_pct": round(100 * connected / total, 1) if total else 0,
            "qualified": by_outcome.get("interested", 0),
            "qualify_rate_pct": round(100 * by_outcome.get("interested", 0) / connected, 1) if connected else 0,
            "avg_duration_s": round(secs / connected, 1) if connected else 0, "by_outcome": by_outcome,
            "answered_today": None, "missed_today": None}


@router.get("/live")
def live(ctx: Ctx = Depends(current)):
    qy = ctx.db.query(Call).filter(Call.workspace_id == ctx.ws.id, Call.status.in_(["queued", "ringing", "in_progress"]))
    return calls_out(ctx.db, qy.order_by(Call.created_at).all())


@router.get("/export.csv")
def export_csv(f: dict = Depends(_common), transcript: bool = False, recordings: bool = False,
               filename: str = "calls", ctx: Ctx = Depends(current)):
    calls = filtered(ctx, **f).order_by(Call.created_at.desc()).limit(50000).all()
    names = dict(ctx.db.query(Employee.id, Employee.name).filter_by(workspace_id=ctx.ws.id).all())
    leads = {l.id: l for l in ctx.db.query(Lead).filter(Lead.id.in_({c.lead_id for c in calls if c.lead_id}))}
    keys = sorted({k for c in calls for k in (c.captured or {})})
    buf = io.StringIO()
    w = csv.writer(buf)
    head = ["call_id", "created_at", "direction", "source", "employee", "phone", "contact", "outcome", "duration_s",
            "cost_inr", "summary", *[f"captured.{k}" for k in keys]]
    w.writerow(head + (["transcript"] if transcript else []) + (["recording_url"] if recordings else []))
    for c in calls:
        lead = leads.get(c.lead_id)
        line = [c.id, iso(c.created_at), c.direction, c.source, names.get(c.employee_id, ""), c.to_number,
                lead.name if lead else "", c.outcome or "", c.duration_s, inr(c.cost_paise), c.summary,
                *[(c.captured or {}).get(k, "") for k in keys]]
        if transcript:
            line.append("\n".join(f"{t['role']}: {t['content']}" for t in c.transcript or []))
        if recordings:
            line.append(calls_out(ctx.db, [c])[0]["recording_url"] or "")
        w.writerow([("'" + s) if isinstance(s, str) and s[:1] in "=+-@" else s for s in line])
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "-_")[:80] or "calls"
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'})


@router.get("/{call_id}")
def get_call(call_id: str, ctx: Ctx = Depends(current)):
    c = owned(ctx.db, Call, call_id, ctx.ws.id)
    return calls_out(ctx.db, [c], detail=True)[0]


@router.post("/{call_id}/redial", status_code=201)
def redial(call_id: str, ctx: Ctx = Depends(current)):
    c = owned(ctx.db, Call, call_id, ctx.ws.id)
    emp = ctx.db.get(Employee, c.employee_id)
    if not emp or emp.status == "archived":
        raise HTTPException(409, "Employee is unavailable")
    phone = c.to_number if c.direction == "outbound" else c.from_number
    if not phone or phone == "web":
        raise HTTPException(409, "This call has no number to redial")
    sc = ScheduledCall(workspace_id=ctx.ws.id, employee_id=emp.id, lead_id=c.lead_id, phone=phone,
                       name=c.pre_call.get("name", ""), vars={k: v for k, v in c.pre_call.items() if k != "name"},
                       source="manual", run_at=utcnow())
    ctx.db.add(sc)
    ctx.db.commit()
    return row(sc)


@router.get("/{call_id}/recording.wav")
def recording(call_id: str, sig: str, db=Depends(get_db)):
    """Signed-URL audio (an <audio> tag can't send a bearer token). Simulated: a soft tone per agent turn."""
    claims = decode_token(sig, "rec")
    if claims["sub"] != call_id:
        raise HTTPException(403, "signature does not match call")
    c = db.get(Call, call_id)
    if not c or c.duration_s <= 0:
        raise HTTPException(404, "No recording")
    rate, secs = 8000, min(c.duration_s, 120)
    marks = [(t["t"], t["role"]) for t in c.transcript or []] + [(secs, None)]
    tones = {"assistant": 220, "user": 330}
    frames = bytearray(2 * rate * int(marks[0][0]))  # silence while ringing
    for (start, role), (end, _) in zip(marks, marks[1:]):
        n, freq = max(0, int(rate * (min(end, secs) - start))), tones.get(role, 0)
        frames += b"".join(struct.pack("<h", int(1200 * math.sin(2 * math.pi * freq * i / rate))) for i in range(n))
    frames = frames[:2 * rate * secs]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1), wf.setsampwidth(2), wf.setframerate(rate)
        wf.writeframes(bytes(frames))
    return Response(buf.getvalue(), media_type="audio/wav")
