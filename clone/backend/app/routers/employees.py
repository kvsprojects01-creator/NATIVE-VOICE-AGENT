"""AI employees (agents) and everything hanging off them."""
import secrets
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .. import analytics, config
from ..catalog import VOICES_BY_ID
from ..models import (Call, Campaign, CustomApi, Delivery, Employee, EmployeeVersion, Knowledge, Lead, PhoneNumber,
                      ScheduledCall, WebhookEvent, utcnow)
from ..runner import start_now
from ..security import Ctx, current
from ..services import (IST, calls_out, campaign_out, create_call, delivery_payload, employee_out, intake_lead,
                        send_delivery)
from ..providers.voice_ai import get_voice_ai
from ..util import check_outbound_url, iso, owned, phone_or_422, row

router = APIRouter(prefix="/employees", tags=["employees"])

Channel = Literal["instant", "bulk", "inbound"]
Language = Literal["Hindi", "Telugu", "Tamil", "Kannada", "Malayalam", "Marathi", "English"]
SNAPSHOT_FIELDS = ("name", "role", "channel", "language", "extra_languages", "voice_id", "tier", "welcome_message",
                   "script", "agent_information", "sections", "variables", "config")
KNOWLEDGE_LIMIT_CHARS = 20000


class Variable(BaseModel):
    model_config = ConfigDict(extra="allow")
    key: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    label: str = Field(default="", max_length=120)


class EmployeeIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(default="", max_length=200)
    channel: Channel | None = None
    mode: Channel | None = None  # original UI's name for channel
    language: Language = "Hindi"
    extra_languages: list[Language] = []
    voice_id: str = "P01"
    tier: Literal["standard", "premium"] | None = None
    welcome_message: str = Field(default="", max_length=2000)
    script: str = Field(default="", max_length=50000)
    agent_information: str = Field(default="", max_length=20000)
    sections: list[dict] = []
    variables: list[Variable] = []


class EmployeePatch(EmployeeIn):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    language: Language | None = None
    extra_languages: list[Language] | None = None
    voice_id: str | None = None
    welcome_message: str | None = Field(default=None, max_length=2000)
    script: str | None = Field(default=None, max_length=50000)
    agent_information: str | None = Field(default=None, max_length=20000)
    role: str | None = Field(default=None, max_length=200)
    sections: list[dict] | None = None
    variables: list[Variable] | None = None


def _apply_fields(e: Employee, data: dict) -> None:
    if data.get("mode") and not data.get("channel"):
        data["channel"] = data["mode"]
    data.pop("mode", None)
    if "voice_id" in data and data["voice_id"] is not None:
        if data["voice_id"] not in VOICES_BY_ID:
            raise HTTPException(422, f"unknown voice_id {data['voice_id']}")
        data.setdefault("tier", None)
        data["tier"] = data["tier"] or VOICES_BY_ID[data["voice_id"]]["tier"]
    for k, v in data.items():
        if v is not None and k in SNAPSHOT_FIELDS:
            setattr(e, k, v)
    e.has_unpublished_changes = True


def emp_dep(emp_id: str, ctx: Ctx = Depends(current)) -> tuple[Ctx, Employee]:
    return ctx, owned(ctx.db, Employee, emp_id, ctx.ws.id)


def _cfg(e: Employee, section: str, default: dict | list) -> dict | list:
    return (e.config or {}).get(section, default)


def _set_cfg(db: Session, e: Employee, section: str, value, mark_changed: bool = True):
    e.config = {**(e.config or {}), section: value}
    flag_modified(e, "config")
    if mark_changed:
        e.has_unpublished_changes = True
    db.commit()
    return value


def _snapshot(e: Employee) -> dict:
    return {k: getattr(e, k) for k in SNAPSHOT_FIELDS}


# ---------------------------------------------------------------- CRUD + lifecycle
@router.get("")
def list_employees(include_archived: bool = False, ctx: Ctx = Depends(current)):
    q = ctx.db.query(Employee).filter_by(workspace_id=ctx.ws.id)
    if not include_archived:
        q = q.filter(Employee.status != "archived")
    emps = q.order_by(Employee.created_at.desc()).all()
    out = []
    for e in emps:
        d = employee_out(ctx.db, e)
        d.update(_stats(ctx.db, e))
        out.append(d)
    return out


@router.post("", status_code=201)
def create_employee(body: EmployeeIn, ctx: Ctx = Depends(current)):
    e = Employee(workspace_id=ctx.ws.id, name=body.name, config={})
    data = body.model_dump()
    data["channel"] = data.get("channel") or data.get("mode") or "bulk"
    data["variables"] = [v.model_dump() for v in body.variables]
    _apply_fields(e, data)
    ctx.db.add(e)
    ctx.db.commit()
    analytics.capture(ctx.user.id, "employee_created", {"channel": e.channel, "language": e.language})
    return employee_out(ctx.db, e)


@router.post("/script-bundle/preview")
def preview_bundle(body: dict, ctx: Ctx = Depends(current)):
    bundle = body.get("bundle") or {}
    try:
        parsed = EmployeePatch.model_validate(bundle)
    except ValueError as err:
        return {"valid": False, "errors": str(err)[:2000]}
    warnings = [] if parsed.script or parsed.sections else ["bundle has no script or sections"]
    return {"valid": True, "warnings": warnings, "employee": parsed.model_dump(exclude_none=True)}


@router.get("/{emp_id}")
def get_employee(dep=Depends(emp_dep)):
    ctx, e = dep
    d = employee_out(ctx.db, e)
    d.update(_stats(ctx.db, e))
    return d


@router.patch("/{emp_id}")
def patch_employee(body: EmployeePatch, dep=Depends(emp_dep)):
    ctx, e = dep
    data = body.model_dump(exclude_unset=True)
    if "variables" in data and data["variables"] is not None:
        data["variables"] = [v.model_dump() for v in body.variables]
    _apply_fields(e, data)
    ctx.db.commit()
    return employee_out(ctx.db, e)


@router.delete("/{emp_id}", status_code=204)
def delete_employee(dep=Depends(emp_dep)):
    """Archive (calls, leads and campaigns keep referring to it)."""
    ctx, e = dep
    e.status = "archived"
    ctx.db.query(ScheduledCall).filter_by(employee_id=e.id, status="pending").update({"status": "cancelled"})
    ctx.db.commit()


def _transition(ctx, e, status):
    e.status = status
    ctx.db.commit()
    return employee_out(ctx.db, e)


@router.post("/{emp_id}/activate")
def activate(dep=Depends(emp_dep)):
    ctx, e = dep
    if not e.is_published:
        raise HTTPException(409, "Publish the employee before activating it")
    return _transition(ctx, e, "active")


@router.post("/{emp_id}/deactivate")
def deactivate(dep=Depends(emp_dep)):
    return _transition(*dep, "inactive")


@router.post("/{emp_id}/publish")
def publish(dep=Depends(emp_dep)):
    ctx, e = dep
    last = ctx.db.query(func.max(EmployeeVersion.version)).filter_by(employee_id=e.id).scalar() or 0
    ctx.db.add(EmployeeVersion(employee_id=e.id, version=last + 1, snapshot=_snapshot(e), note="published"))
    e.is_published, e.has_unpublished_changes, e.published_at = True, False, utcnow()
    if e.status in ("draft", "archived"):
        e.status = "active"
    ctx.db.commit()
    return {**employee_out(ctx.db, e), "version": last + 1}


def _restore(ctx, e, snap: dict):
    for k, v in snap.items():
        if k in SNAPSHOT_FIELDS:
            setattr(e, k, v)


@router.post("/{emp_id}/revert")
def revert(dep=Depends(emp_dep)):
    """Drop unpublished edits: go back to the last published version."""
    ctx, e = dep
    v = ctx.db.query(EmployeeVersion).filter_by(employee_id=e.id).order_by(EmployeeVersion.version.desc()).first()
    if not v:
        raise HTTPException(409, "Nothing published to revert to")
    _restore(ctx, e, v.snapshot)
    e.has_unpublished_changes = False
    ctx.db.commit()
    return employee_out(ctx.db, e)


@router.get("/{emp_id}/versions")
def versions(dep=Depends(emp_dep)):
    ctx, e = dep
    vs = ctx.db.query(EmployeeVersion).filter_by(employee_id=e.id).order_by(EmployeeVersion.version.desc()).all()
    return [{"id": v.id, "version": v.version, "note": v.note, "created_at": iso(v.created_at),
             "name": v.snapshot.get("name")} for v in vs]


@router.post("/{emp_id}/versions/{version_id}/restore")
def restore_version(version_id: str, dep=Depends(emp_dep)):
    ctx, e = dep
    v = ctx.db.get(EmployeeVersion, version_id)
    if not v or v.employee_id != e.id:
        raise HTTPException(404, "Version not found")
    _restore(ctx, e, v.snapshot)
    e.has_unpublished_changes = True  # restored copy is a draft until published again
    ctx.db.commit()
    return employee_out(ctx.db, e)


@router.post("/{emp_id}/reset")
def reset_training(dep=Depends(emp_dep)):
    """Clear learned knowledge and dismissed suggestions (script is untouched)."""
    ctx, e = dep
    n = ctx.db.query(Knowledge).filter_by(employee_id=e.id).delete()
    _set_cfg(ctx.db, e, "training_dismissed", [], mark_changed=False)
    return {"ok": True, "knowledge_removed": n}


@router.post("/{emp_id}/switch-mode")
def switch_mode(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    if body.get("mode") not in ("instant", "bulk", "inbound"):
        raise HTTPException(422, "mode must be instant|bulk|inbound")
    e.channel, e.has_unpublished_changes = body["mode"], True
    ctx.db.commit()
    return employee_out(ctx.db, e)


@router.put("/{emp_id}/number")
def set_number(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    num_id = body.get("number_id")
    if e.number_id:
        old = ctx.db.get(PhoneNumber, e.number_id)
        if old:
            old.assigned_employee_id = None
    if num_id:
        num = owned(ctx.db, PhoneNumber, num_id, ctx.ws.id)
        if num.assigned_employee_id and num.assigned_employee_id != e.id:
            prev = ctx.db.get(Employee, num.assigned_employee_id)
            if prev:
                prev.number_id = None
        num.assigned_employee_id = e.id
    e.number_id = num_id or None
    ctx.db.commit()
    return employee_out(ctx.db, e)


# ---------------------------------------------------------------- config sections
DEFAULTS = {
    "dialer": {"auto_callback": True, "max_attempts": 3, "retry_gap_min": 5, "calling_window": "09:00-21:00",
               "voicemail_action": "hangup", "max_call_duration_s": 600},
    "inbound": {"enabled": True, "take_messages": True, "forward_to": None, "business_hours": None,
                "after_hours_message": ""},
    "outcome_prompts": {},
}
DEFAULT_OUTCOME_PROMPTS = {
    "interested": "Caller wants to proceed or asked for details/pricing.",
    "callback": "Caller asked to be called at another time.",
    "not_interested": "Caller declined clearly.",
}


def _section_routes(path: str, section: str, mark_changed: bool):
    @router.get(f"/{{emp_id}}/{path}")
    def get_section(dep=Depends(emp_dep)):
        _, e = dep
        return {**DEFAULTS.get(section, {}), **_cfg(e, section, {})}

    @router.put(f"/{{emp_id}}/{path}")
    def put_section(body: dict, dep=Depends(emp_dep)):
        ctx, e = dep
        if len(str(body)) > 20000:
            raise HTTPException(413, "settings too large")
        merged = {**DEFAULTS.get(section, {}), **_cfg(e, section, {}), **body}
        return _set_cfg(ctx.db, e, section, merged, mark_changed)

    get_section.__name__, put_section.__name__ = f"get_{section}", f"put_{section}"


_section_routes("dialer-settings", "dialer", False)
_section_routes("inbound-settings", "inbound", True)


@router.get("/{emp_id}/outcome-prompts")
def get_outcome_prompts(dep=Depends(emp_dep)):
    _, e = dep
    return {"defaults": DEFAULT_OUTCOME_PROMPTS, "custom": _cfg(e, "outcome_prompts", {})}


@router.put("/{emp_id}/outcome-prompts")
def put_outcome_prompts(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    custom = body.get("custom") or {}
    if not isinstance(custom, dict) or not all(isinstance(v, str) and len(v) <= 2000 for v in custom.values()):
        raise HTTPException(422, "custom must map outcome -> prompt text")
    _set_cfg(ctx.db, e, "outcome_prompts", custom)
    return {"defaults": DEFAULT_OUTCOME_PROMPTS, "custom": custom}


class VariablesIn(BaseModel):
    variables: list[Variable]


@router.get("/{emp_id}/pre-variables")
def get_pre_vars(dep=Depends(emp_dep)):
    return {"variables": _cfg(dep[1], "pre_variables", [])}


@router.put("/{emp_id}/pre-variables")
def put_pre_vars(body: VariablesIn, dep=Depends(emp_dep)):
    ctx, e = dep
    return {"variables": _set_cfg(ctx.db, e, "pre_variables", [v.model_dump() for v in body.variables])}


@router.put("/{emp_id}/capture-variables")
def put_capture_vars(body: VariablesIn, dep=Depends(emp_dep)):
    ctx, e = dep
    e.variables, e.has_unpublished_changes = [v.model_dump() for v in body.variables], True
    ctx.db.commit()
    return employee_out(ctx.db, e)


# ---------------------------------------------------------------- script bundle
@router.get("/{emp_id}/script-bundle")
def get_bundle(dep=Depends(emp_dep)):
    _, e = dep
    snap = _snapshot(e)
    snap.pop("config")
    return {"bundle": snap, "format": "telecall-clone/v1"}


@router.post("/{emp_id}/script-bundle")
def apply_bundle(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    parsed = EmployeePatch.model_validate(body.get("bundle") or {})
    data = parsed.model_dump(exclude_none=True)
    if parsed.variables is not None:
        data["variables"] = [v.model_dump() for v in parsed.variables]
    if body.get("mode", "replace") == "merge":
        data = {k: v for k, v in data.items() if v not in ("", [], {})}
    _apply_fields(e, data)
    ctx.db.commit()
    return employee_out(ctx.db, e)


@router.post("/{emp_id}/setup-help")
def setup_help(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    req = {"id": secrets.token_hex(6), "message": str(body.get("message", ""))[:2000],
           "phone": body.get("phone"), "created_at": iso(utcnow()), "status": "requested"}
    _set_cfg(ctx.db, e, "setup_help", req, mark_changed=False)
    return {"ok": True, "request": req}


# ---------------------------------------------------------------- knowledge / teach
@router.get("/{emp_id}/knowledge")
def list_knowledge(dep=Depends(emp_dep)):
    ctx, e = dep
    return [row(k) for k in ctx.db.query(Knowledge).filter_by(employee_id=e.id).order_by(Knowledge.created_at).all()]


def _used_chars(db, e):
    return db.query(func.coalesce(func.sum(func.length(Knowledge.text)), 0)).filter_by(employee_id=e.id).scalar()


def _add_knowledge(db, e, items: list[dict]) -> list[dict]:
    added_chars = sum(len(str(i.get("text", ""))) for i in items)
    if _used_chars(db, e) + added_chars > KNOWLEDGE_LIMIT_CHARS:
        raise HTTPException(413, "Knowledge budget exceeded")
    out = []
    for i in items:
        text = str(i.get("text", "")).strip()
        if not text:
            raise HTTPException(422, "knowledge text is required")
        k = Knowledge(employee_id=e.id, kind=str(i.get("kind") or "fact")[:32], text=text,
                      category=str(i.get("category") or "general")[:64], source=str(i.get("source") or "text")[:32])
        db.add(k)
        out.append(k)
    e.has_unpublished_changes = True
    db.commit()
    return [row(k) for k in out]


@router.post("/{emp_id}/knowledge", status_code=201)
def add_knowledge(body: list[dict], dep=Depends(emp_dep)):
    ctx, e = dep
    return _add_knowledge(ctx.db, e, body)


@router.get("/{emp_id}/knowledge/budget")
def knowledge_budget(dep=Depends(emp_dep)):
    ctx, e = dep
    used = _used_chars(ctx.db, e)
    return {"used_chars": used, "limit_chars": KNOWLEDGE_LIMIT_CHARS, "remaining_chars": KNOWLEDGE_LIMIT_CHARS - used,
            "items": ctx.db.query(Knowledge).filter_by(employee_id=e.id).count()}


@router.patch("/{emp_id}/knowledge/{kid}")
def patch_knowledge(kid: str, body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    k = ctx.db.get(Knowledge, kid)
    if not k or k.employee_id != e.id:
        raise HTTPException(404, "Knowledge not found")
    for f in ("text", "kind", "category"):
        if isinstance(body.get(f), str) and body[f].strip():
            setattr(k, f, body[f].strip())
    ctx.db.commit()
    return row(k)


@router.delete("/{emp_id}/knowledge/{kid}", status_code=204)
def delete_knowledge(kid: str, dep=Depends(emp_dep)):
    ctx, e = dep
    k = ctx.db.get(Knowledge, kid)
    if not k or k.employee_id != e.id:
        raise HTTPException(404, "Knowledge not found")
    ctx.db.delete(k)
    ctx.db.commit()


@router.post("/{emp_id}/teach")
def teach(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(422, "text is required")
    # shortcut: one fact per non-empty line; an LLM extraction pass would split/clean better.
    facts = [ln.strip(" -*\t") for ln in text.splitlines() if ln.strip(" -*\t")]
    return {"added": _add_knowledge(ctx.db, e, [{"text": f, "source": body.get("source", "text")} for f in facts])}


async def _teach_upload(dep, file: UploadFile, source: str):
    ctx, e = dep
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "file too large (10 MB max)")
    # simulated extraction: real build would OCR the image / transcribe the voice note (Sarvam STT)
    note = f"[{source}] {file.filename or 'upload'} ({len(data)} bytes) — content extraction simulated"
    return {"added": _add_knowledge(ctx.db, e, [{"text": note, "source": source, "kind": "note"}])}


@router.post("/{emp_id}/teach/image")
async def teach_image(file: UploadFile = File(...), dep=Depends(emp_dep)):
    return await _teach_upload(dep, file, "image")


@router.post("/{emp_id}/teach/voice")
async def teach_voice(file: UploadFile = File(...), dep=Depends(emp_dep)):
    return await _teach_upload(dep, file, "voice")


@router.get("/{emp_id}/training/suggestions")
def training_suggestions(dep=Depends(emp_dep)):
    ctx, e = dep
    rows = dict(ctx.db.query(Call.outcome, func.count()).filter(Call.employee_id == e.id, Call.status == "completed")
                .group_by(Call.outcome).all())
    total = sum(rows.values())
    sugg = []
    if total and rows.get("not_interested", 0) / total > 0.35:
        sugg.append({"id": "objections", "title": "Many callers decline early",
                     "body": "Add answers to common objections in the script."})
    if not e.variables:
        sugg.append({"id": "capture", "title": "Capture key details",
                     "body": "Add capture variables (e.g. budget, city) so leads are easier to qualify."})
    if ctx.db.query(Knowledge).filter_by(employee_id=e.id).count() == 0:
        sugg.append({"id": "knowledge", "title": "Teach your business",
                     "body": "Add facts about pricing, timings and location."})
    dismissed = set(_cfg(e, "training_dismissed", []))
    return [s for s in sugg if s["id"] not in dismissed]


@router.post("/{emp_id}/training/suggestions/dismiss")
def dismiss_suggestion(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    ids = set(_cfg(e, "training_dismissed", [])) | {str(body.get("id", ""))}
    _set_cfg(ctx.db, e, "training_dismissed", sorted(i for i in ids if i), mark_changed=False)
    return {"ok": True}


# ---------------------------------------------------------------- sandbox / test calls
def _system_prompt(db, e: Employee) -> str:
    facts = "\n".join(f"- {k.text}" for k in db.query(Knowledge).filter_by(employee_id=e.id).limit(100))
    return f"You are {e.name}, {e.role or 'a telecaller'}.\n{e.agent_information}\n{e.script}\nFacts:\n{facts}"


def _sandbox(body: dict, dep):
    ctx, e = dep
    msgs = body.get("messages")
    if not isinstance(msgs, list) or len(msgs) > 100:
        raise HTTPException(422, "messages must be a list (max 100)")
    msgs = [{"role": m.get("role"), "content": str(m.get("content", ""))[:4000]} for m in msgs if isinstance(m, dict)]
    reply, trace = get_voice_ai().chat(_system_prompt(ctx.db, e), msgs, e.language)
    return {"reply": reply, "message": {"role": "assistant", "content": reply},
            "provider": trace["provider"], "latency_ms": trace["latency_ms"]}


@router.post("/{emp_id}/sandbox/chat")
def sandbox_chat(body: dict, dep=Depends(emp_dep)):
    return _sandbox(body, dep)


@router.post("/{emp_id}/sandbox/call")
def sandbox_call(body: dict, dep=Depends(emp_dep)):
    return {**_sandbox(body, dep), "audio_url": None}


@router.post("/{emp_id}/web-test-call", status_code=201)
def web_test_call(dep=Depends(emp_dep)):
    ctx, e = dep
    call = create_call(ctx.db, ws_id=ctx.ws.id, emp=e, to="web", source="web", name=ctx.user.name,
                       direction="inbound" if e.channel == "inbound" else "outbound", is_web_call=True)
    start_now(call.id, ctx.ws.name)
    return {"call_id": call.id, "status": call.status, "simulated": True}


@router.post("/{emp_id}/outbound-test-call", status_code=201)
def outbound_test_call(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    to = phone_or_422(body.get("to_number"))
    call = create_call(ctx.db, ws_id=ctx.ws.id, emp=e, to=to, source="test",
                       name=str(body.get("owner_name") or ctx.user.name)[:200], pre_call=body.get("prevars") or {})
    start_now(call.id, ctx.ws.name)
    return {"call_id": call.id, "status": call.status, "to_number": to}


@router.post("/{emp_id}/call-number", status_code=201)
def call_number(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    phone = phone_or_422(body.get("phone"))
    vars_ = body.get("vars") if isinstance(body.get("vars"), dict) else {}
    sc = ScheduledCall(workspace_id=ctx.ws.id, employee_id=e.id, phone=phone, name=str(body.get("name") or "")[:200],
                       vars=vars_, source="manual", run_at=utcnow())
    ctx.db.add(sc)
    ctx.db.commit()
    return row(sc)


# ---------------------------------------------------------------- stats / related lists
def _stats(db, e: Employee) -> dict:
    day_start = utcnow().astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    calls_today, sec_today, spend_today = db.query(
        func.count(Call.id), func.coalesce(func.sum(Call.duration_s), 0), func.coalesce(func.sum(Call.cost_paise), 0)
    ).filter(Call.employee_id == e.id, Call.created_at >= day_start).one()
    last = db.query(func.max(Call.created_at)).filter(Call.employee_id == e.id).scalar()
    return {"calls_today": calls_today, "minutes_today": round(sec_today / 60, 1), "spend_today_inr": spend_today / 100,
            "leads_count": db.query(Lead).filter_by(employee_id=e.id).count(),
            "qualified_count": db.query(Lead).filter_by(employee_id=e.id, status="qualified").count(),
            "last_active": iso(last)}


@router.get("/{emp_id}/stats")
def stats(dep=Depends(emp_dep)):
    ctx, e = dep
    return _stats(ctx.db, e)


@router.get("/{emp_id}/scheduled-calls")
def emp_scheduled(dep=Depends(emp_dep)):
    ctx, e = dep
    rows = (ctx.db.query(ScheduledCall).filter(ScheduledCall.employee_id == e.id,
                                               ScheduledCall.status.in_(["pending", "calling"]))
            .order_by(ScheduledCall.run_at).limit(500).all())
    return [row(r) for r in rows]


# ---------------------------------------------------------------- custom APIs (tools)
class CustomApiIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    url: str = Field(default="", max_length=2000)
    headers: dict[str, str] = {}
    body_template: str = Field(default="", max_length=20000)
    trigger: str = Field(default="during_call", max_length=32)
    enabled: bool = True
    extra: dict = {}


def _api_out(a: CustomApi) -> dict:
    d = row(a)
    d["headers"] = {k: ("••••" if k.lower() in ("authorization", "x-api-key") else v) for k, v in a.headers.items()}
    return d


@router.get("/{emp_id}/custom-apis")
def list_apis(dep=Depends(emp_dep)):
    ctx, e = dep
    return [_api_out(a) for a in ctx.db.query(CustomApi).filter_by(employee_id=e.id).order_by(CustomApi.created_at)]


@router.post("/{emp_id}/custom-apis", status_code=201)
def create_api(body: CustomApiIn, dep=Depends(emp_dep)):
    ctx, e = dep
    if body.url:
        check_outbound_url(body.url)
    a = CustomApi(employee_id=e.id, **body.model_dump())
    ctx.db.add(a)
    ctx.db.commit()
    return _api_out(a)


@router.post("/{emp_id}/custom-apis/whatsapp", status_code=201)
def create_whatsapp(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    a = CustomApi(employee_id=e.id, kind="whatsapp", name=str(body.get("name") or "WhatsApp message")[:120],
                  trigger=str(body.get("trigger") or "after_call")[:32],
                  extra={k: body[k] for k in ("template", "phone_number_id", "language", "outcomes") if k in body})
    ctx.db.add(a)
    ctx.db.commit()
    return _api_out(a)


@router.post("/{emp_id}/custom-apis/test")
async def test_api(body: dict, dep=Depends(emp_dep)):
    import httpx
    url = check_outbound_url(str(body.get("url", "")))
    method = str(body.get("method", "POST")).upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise HTTPException(422, "bad method")
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as cl:
            r = await cl.request(method, url, headers=body.get("headers") or {},
                                 content=body.get("body") if isinstance(body.get("body"), str) else None,
                                 json=body.get("body") if isinstance(body.get("body"), dict) else None)
        return {"ok": r.status_code < 400, "status_code": r.status_code, "response_snippet": r.text[:1000]}
    except httpx.HTTPError as err:
        return {"ok": False, "status_code": None, "error": str(err)[:300] or err.__class__.__name__}


def _api(ctx, e, api_id) -> CustomApi:
    a = ctx.db.get(CustomApi, api_id)
    if not a or a.employee_id != e.id:
        raise HTTPException(404, "Custom API not found")
    return a


@router.patch("/{emp_id}/custom-apis/{api_id}")
def patch_api(api_id: str, body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    a = _api(ctx, e, api_id)
    merged = CustomApiIn.model_validate({**row(a), **body})
    if merged.url and merged.url != a.url:
        check_outbound_url(merged.url)
    for k, v in merged.model_dump().items():
        setattr(a, k, v)
    ctx.db.commit()
    return _api_out(a)


@router.patch("/{emp_id}/custom-apis/{api_id}/whatsapp")
def patch_whatsapp(api_id: str, body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    a = _api(ctx, e, api_id)
    a.extra = {**a.extra, **{k: body[k] for k in ("template", "phone_number_id", "language", "outcomes") if k in body}}
    if "enabled" in body:
        a.enabled = bool(body["enabled"])
    ctx.db.commit()
    return _api_out(a)


@router.delete("/{emp_id}/custom-apis/{api_id}", status_code=204)
def delete_api(api_id: str, dep=Depends(emp_dep)):
    ctx, e = dep
    ctx.db.delete(_api(ctx, e, api_id))
    ctx.db.commit()


# ---------------------------------------------------------------- google calendar (stub)
@router.get("/{emp_id}/google-calendar")
def gcal(dep=Depends(emp_dep)):
    return {"connected": False, **_cfg(dep[1], "google_calendar", {})}


@router.get("/{emp_id}/google-calendar/connect")
def gcal_connect(reuse: bool = True, dep=Depends(emp_dep)):
    """Stub: real build redirects to Google OAuth; here the connection is marked done immediately."""
    ctx, e = dep
    cal = {"connected": True, "email": ctx.user.email, "calendar_id": "primary", "slot_minutes": 30,
           "connected_at": iso(utcnow()), "simulated": True}
    _set_cfg(ctx.db, e, "google_calendar", cal, mark_changed=False)
    return {**cal, "auth_url": None}


@router.get("/{emp_id}/google-calendar/reuse-available")
def gcal_reuse(dep=Depends(emp_dep)):
    ctx, e = dep
    for other in ctx.db.query(Employee).filter(Employee.workspace_id == ctx.ws.id, Employee.id != e.id):
        cal = _cfg(other, "google_calendar", {})
        if cal.get("connected"):
            return {"available": True, "email": cal.get("email")}
    return {"available": False, "email": None}


@router.patch("/{emp_id}/google-calendar")
def gcal_patch(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    cal = _cfg(e, "google_calendar", {})
    if not cal.get("connected"):
        raise HTTPException(409, "Google Calendar is not connected")
    allowed = {k: body[k] for k in ("calendar_id", "slot_minutes", "booking_window_days", "working_hours") if k in body}
    return _set_cfg(ctx.db, e, "google_calendar", {**cal, **allowed}, mark_changed=False)


@router.delete("/{emp_id}/google-calendar", status_code=204)
def gcal_delete(dep=Depends(emp_dep)):
    ctx, e = dep
    _set_cfg(ctx.db, e, "google_calendar", {"connected": False}, mark_changed=False)


@router.post("/{emp_id}/google-calendar/test-booking")
def gcal_test(dep=Depends(emp_dep)):
    _, e = dep
    cal = _cfg(e, "google_calendar", {})
    if not cal.get("connected"):
        raise HTTPException(409, "Google Calendar is not connected")
    start = (utcnow() + timedelta(days=1)).replace(minute=0, second=0, microsecond=0)
    return {"ok": True, "simulated": True, "event": {"summary": f"Test booking by {e.name}", "start": iso(start),
                                                     "end": iso(start + timedelta(minutes=cal.get("slot_minutes", 30)))}}


# ---------------------------------------------------------------- lead webhook (instant intake)
def _hook_out(e: Employee) -> dict:
    h = e.lead_webhook or {}
    return {"enabled": bool(h.get("enabled")), "slug": e.webhook_slug,
            "intake_url": f"{config.PUBLIC_BASE_URL}/lead-intake/{e.webhook_slug}" if e.webhook_slug else None,
            "has_secret": bool(h.get("secret")), "secret_hint": ("…" + h["secret"][-4:]) if h.get("secret") else None,
            "secret_header": "X-Lead-Secret", "field_map": h.get("field_map", {}),
            "consent_source": h.get("consent_source"), "consent_confirmed_at": h.get("consent_confirmed_at"),
            "created_at": h.get("created_at")}


def _save_hook(ctx, e, h):
    e.lead_webhook = h
    flag_modified(e, "lead_webhook")
    ctx.db.commit()


@router.get("/{emp_id}/lead-webhook")
def get_hook(dep=Depends(emp_dep)):
    return _hook_out(dep[1])


@router.post("/{emp_id}/lead-webhook", status_code=201)
def create_hook(body: dict | None = None, dep=Depends(emp_dep)):
    """Create (or re-enable) the intake URL. The secret is returned in full only here, on rotate and on reveal."""
    ctx, e = dep
    body = body or {}
    h = dict(e.lead_webhook or {})
    if not e.webhook_slug:
        e.webhook_slug = secrets.token_urlsafe(9).replace("-", "").replace("_", "")[:12].lower()
    h.setdefault("secret", "lsk_" + secrets.token_urlsafe(24))
    h.setdefault("created_at", iso(utcnow()))
    h["enabled"] = bool(body.get("enabled", True))
    if isinstance(body.get("field_map"), dict):
        h["field_map"] = body["field_map"]
    _save_hook(ctx, e, h)
    return {**_hook_out(e), "secret": h["secret"]}


@router.patch("/{emp_id}/lead-webhook")
def patch_hook(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    if not e.webhook_slug:
        raise HTTPException(404, "Lead webhook not created")
    h = dict(e.lead_webhook or {})
    if "enabled" in body:
        h["enabled"] = bool(body["enabled"])
    if isinstance(body.get("field_map"), dict):
        h["field_map"] = body["field_map"]
    _save_hook(ctx, e, h)
    return _hook_out(e)


@router.post("/{emp_id}/lead-webhook/consent")
def hook_consent(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    if not body.get("consent_confirmed"):
        raise HTTPException(422, "consent_confirmed must be true")
    h = {**(e.lead_webhook or {}), "consent_source": str(body.get("consent_source") or "")[:200],
         "consent_confirmed_at": iso(utcnow())}
    _save_hook(ctx, e, h)
    return _hook_out(e)


@router.get("/{emp_id}/lead-webhook/reveal-secret")
def reveal_secret(dep=Depends(emp_dep)):
    _, e = dep
    if not (e.lead_webhook or {}).get("secret"):
        raise HTTPException(404, "Lead webhook not created")
    return {"secret": e.lead_webhook["secret"]}


@router.post("/{emp_id}/lead-webhook/rotate-secret")
def rotate_secret(dep=Depends(emp_dep)):
    ctx, e = dep
    if not e.webhook_slug:
        raise HTTPException(404, "Lead webhook not created")
    h = {**(e.lead_webhook or {}), "secret": "lsk_" + secrets.token_urlsafe(24)}
    _save_hook(ctx, e, h)
    return {"secret": h["secret"], **_hook_out(e)}


def map_payload(e: Employee, payload: dict) -> dict:
    """Apply the webhook's field_map ({their_field: our_field}) to an intake payload."""
    fm = (e.lead_webhook or {}).get("field_map") or {}
    return {fm.get(k, k): v for k, v in payload.items()}


@router.post("/{emp_id}/lead-webhook/test")
def test_hook(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    payload = map_payload(e, body.get("payload") or {})
    try:
        phone = phone_or_422(payload.get("phone") or payload.get("mobile") or payload.get("phone_number"))
    except HTTPException as err:
        ctx.db.add(WebhookEvent(workspace_id=ctx.ws.id, employee_id=e.id, status="rejected", error=err.detail,
                                payload=payload))
        ctx.db.commit()
        return {"ok": False, "error": err.detail}
    if not body.get("dispatch"):
        return {"ok": True, "dispatched": False, "preview": {"phone": phone, "name": payload.get("name"),
                                                             "fields": payload}}
    lead, sc = intake_lead(ctx.db, e, payload, source="instant")
    ctx.db.add(WebhookEvent(workspace_id=ctx.ws.id, employee_id=e.id, status="test", payload=payload, lead_id=lead.id))
    ctx.db.commit()
    return {"ok": True, "dispatched": True, "lead_id": lead.id, "scheduled_call_id": sc.id}


@router.post("/{emp_id}/test-lead", status_code=202)
def test_lead(body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    payload = {**(body.get("vars") or {}), "phone": body.get("phone"), "name": body.get("name")}
    phone_or_422(payload["phone"])
    lead, sc = intake_lead(ctx.db, e, payload, source="instant")
    return {"accepted": True, "lead_id": lead.id, "scheduled_call_id": sc.id}


@router.get("/{emp_id}/webhook-events")
def webhook_events(limit: int = Query(50, ge=1, le=500), dep=Depends(emp_dep)):
    ctx, e = dep
    evs = (ctx.db.query(WebhookEvent).filter_by(employee_id=e.id).order_by(WebhookEvent.created_at.desc())
           .limit(limit).all())
    return [row(ev, exclude=("workspace_id",)) for ev in evs]


# ---------------------------------------------------------------- deliveries (outbound webhooks)
class DeliveryIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(default="Webhook", max_length=120)
    url: str = Field(max_length=2000)
    events: list[str] = ["call.completed"]
    outcomes: list[str] = []
    include_transcript: bool = True
    enabled: bool = True


def _delivery_out(d: Delivery, reveal=False) -> dict:
    out = row(d, exclude=("secret",))
    out["secret_hint"] = "…" + d.secret[-4:]
    if reveal:
        out["secret"] = d.secret
    return out


def _delivery(ctx, e, did) -> Delivery:
    d = ctx.db.get(Delivery, did)
    if not d or d.employee_id != e.id:
        raise HTTPException(404, "Delivery not found")
    return d


@router.get("/{emp_id}/deliveries")
def list_deliveries(dep=Depends(emp_dep)):
    ctx, e = dep
    return [_delivery_out(d) for d in ctx.db.query(Delivery).filter_by(employee_id=e.id).order_by(Delivery.created_at)]


@router.post("/{emp_id}/deliveries", status_code=201)
def create_delivery(body: DeliveryIn, dep=Depends(emp_dep)):
    ctx, e = dep
    check_outbound_url(body.url)
    d = Delivery(employee_id=e.id, secret="whsec_" + secrets.token_urlsafe(24), **body.model_dump())
    ctx.db.add(d)
    ctx.db.commit()
    return _delivery_out(d, reveal=True)


@router.patch("/{emp_id}/deliveries/{did}")
def patch_delivery(did: str, body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    d = _delivery(ctx, e, did)
    merged = DeliveryIn.model_validate({**row(d), **body})
    if merged.url != d.url:
        check_outbound_url(merged.url)
    for k, v in merged.model_dump().items():
        setattr(d, k, v)
    ctx.db.commit()
    return _delivery_out(d)


@router.delete("/{emp_id}/deliveries/{did}", status_code=204)
def delete_delivery(did: str, dep=Depends(emp_dep)):
    ctx, e = dep
    ctx.db.delete(_delivery(ctx, e, did))
    ctx.db.commit()


@router.post("/{emp_id}/deliveries/{did}/test")
async def test_delivery(did: str, dep=Depends(emp_dep)):
    ctx, e = dep
    d = _delivery(ctx, e, did)
    sample = (ctx.db.query(Call).filter_by(employee_id=e.id, status="completed").order_by(Call.created_at.desc()).first())
    payload = (delivery_payload(ctx.db, sample, d.include_transcript) if sample
               else {"event": "call.completed", "event_id": secrets.token_hex(8), "test": True,
                     "call": {"id": "test", "outcome": "interested", "duration_s": 42}})
    payload["test"] = True
    return await send_delivery(d.id, payload)


# ---------------------------------------------------------------- actions
ACTIONS = [
    {"key": "end_call", "label": "End the call politely", "default": True},
    {"key": "transfer_call", "label": "Transfer to a human", "default": False},
    {"key": "book_appointment", "label": "Book on Google Calendar", "default": False},
    {"key": "send_whatsapp", "label": "Send a WhatsApp message", "default": False},
    {"key": "schedule_callback", "label": "Schedule a callback", "default": True},
    {"key": "take_message", "label": "Take a message for the owner", "default": True},
]


@router.get("/{emp_id}/actions")
def list_actions(dep=Depends(emp_dep)):
    saved = _cfg(dep[1], "actions", {})
    return [{**a, "enabled": saved.get(a["key"], {}).get("enabled", a["default"]),
             "config": saved.get(a["key"], {}).get("config", {})} for a in ACTIONS]


@router.put("/{emp_id}/actions/{key}")
def put_action(key: str, body: dict, dep=Depends(emp_dep)):
    ctx, e = dep
    if key not in {a["key"] for a in ACTIONS}:
        raise HTTPException(404, "Unknown action")
    saved = dict(_cfg(e, "actions", {}))
    saved[key] = {"enabled": bool(body.get("enabled", True)),
                  "config": body.get("config") if isinstance(body.get("config"), dict) else {}}
    _set_cfg(ctx.db, e, "actions", saved)
    return next(a for a in list_actions(dep) if a["key"] == key)


# ---------------------------------------------------------------- campaigns of an employee (used by UI)
@router.get("/{emp_id}/campaigns")
def emp_campaigns(dep=Depends(emp_dep)):
    ctx, e = dep
    return [campaign_out(ctx.db, c, e.name) for c in ctx.db.query(Campaign).filter_by(employee_id=e.id)]


@router.get("/{emp_id}/calls")
def emp_calls(limit: int = Query(100, ge=1, le=1000), dep=Depends(emp_dep)):
    ctx, e = dep
    calls = ctx.db.query(Call).filter_by(employee_id=e.id).order_by(Call.created_at.desc()).limit(limit).all()
    return calls_out(ctx.db, calls)
