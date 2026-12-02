"""Business numbers, extra channels and the (simulated) telecom KYC + purchase flow."""
import hashlib
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm.attributes import flag_modified

from .. import config
from ..catalog import KYC_LOCATIONS
from ..models import ChannelQuote, Employee, PhoneNumber, utcnow
from ..security import Ctx, current
from ..services import debit, number_out
from ..util import aware, iso, owned, row

router = APIRouter(prefix="/numbers", tags=["numbers"])
INCLUDED_CHANNELS = 2
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GST_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


@router.get("")
def list_numbers(ctx: Ctx = Depends(current)):
    names = dict(ctx.db.query(Employee.id, Employee.name).filter_by(workspace_id=ctx.ws.id).all())
    nums = ctx.db.query(PhoneNumber).filter(PhoneNumber.workspace_id == ctx.ws.id, PhoneNumber.status != "released")
    return [number_out(n, names.get(n.assigned_employee_id)) for n in nums.order_by(PhoneNumber.bought_at)]


@router.patch("/{num_id}")
def patch_number(num_id: str, body: dict, ctx: Ctx = Depends(current)):
    n = owned(ctx.db, PhoneNumber, num_id, ctx.ws.id)
    if "label" in body:
        n.label = str(body["label"] or "")[:120]
    if "auto_renew" in body:
        n.auto_renew = bool(body["auto_renew"])
    if "assigned_employee_id" in body:
        new = body["assigned_employee_id"]
        if n.assigned_employee_id:
            old = ctx.db.get(Employee, n.assigned_employee_id)
            if old and old.number_id == n.id:
                old.number_id = None
        if new:
            emp = owned(ctx.db, Employee, new, ctx.ws.id)
            emp.number_id = n.id
        n.assigned_employee_id = new or None
    ctx.db.commit()
    emp = ctx.db.get(Employee, n.assigned_employee_id) if n.assigned_employee_id else None
    return number_out(n, emp.name if emp else None)


@router.delete("/{num_id}", status_code=204)
def release_number(num_id: str, ctx: Ctx = Depends(current)):
    n = owned(ctx.db, PhoneNumber, num_id, ctx.ws.id)
    ctx.db.query(Employee).filter_by(number_id=n.id).update({"number_id": None})
    n.status, n.assigned_employee_id, n.auto_renew = "released", None, False
    ctx.db.commit()


# ---------------------------------------------------------------- channels (concurrent lines)
def _channels(ctx):
    quotes = ctx.db.query(ChannelQuote).filter_by(workspace_id=ctx.ws.id).order_by(ChannelQuote.created_at.desc()).all()
    extra = sum(q.channel_count for q in quotes if q.status == "active")
    return {"channel_count": INCLUDED_CHANNELS + extra, "included": INCLUDED_CHANNELS, "extra": extra,
            "unit_price_inr": config.CHANNEL_PRICE_INR, "renews_every_days": 30,
            "quotes": [row(q, exclude=("workspace_id",)) | {"quote_id": q.id} for q in quotes[:20]]}


@router.get("/channels")
def channels(ctx: Ctx = Depends(current)):
    return _channels(ctx)


@router.post("/channels/quote", status_code=201)
def channel_quote(body: dict, ctx: Ctx = Depends(current)):
    try:
        count = int(body.get("count") or body.get("channel_count") or 0)
    except (TypeError, ValueError):
        count = 0
    if not 1 <= count <= 50:
        raise HTTPException(422, "count must be 1..50")
    q = ChannelQuote(workspace_id=ctx.ws.id, channel_count=count, unit_price_inr=config.CHANNEL_PRICE_INR,
                     total_inr=count * config.CHANNEL_PRICE_INR)
    ctx.db.add(q)
    ctx.db.commit()
    return {**row(q, exclude=("workspace_id",)), "quote_id": q.id,
            "expires_in_s": 900, "balance_inr": ctx.ws.balance_paise / 100}


@router.post("/channels/confirm")
def channel_confirm(body: dict, ctx: Ctx = Depends(current)):
    q = owned(ctx.db, ChannelQuote, str(body.get("quote_id", "")), ctx.ws.id)
    if q.status == "active":
        return _channels(ctx)  # idempotent re-confirm
    if q.status != "quoted":
        raise HTTPException(409, f"quote is {q.status}")
    if (utcnow() - aware(q.created_at)).total_seconds() > 900:
        raise HTTPException(409, "quote expired")
    debit(ctx.db, ctx.ws.id, q.total_inr * 100, "channel", f"{q.channel_count} extra channel(s), 30 days", ref_id=q.id)
    q.status = "active"
    ctx.db.commit()
    return _channels(ctx)


@router.post("/channels/{quote_id}/cancel")
def channel_cancel(quote_id: str, ctx: Ctx = Depends(current)):
    q = owned(ctx.db, ChannelQuote, quote_id, ctx.ws.id)
    q.status = "cancelled"  # no pro-rata refund: the paid period simply isn't renewed
    ctx.db.commit()
    return _channels(ctx)


@router.post("/channels/talk-to-us")
def talk_to_us(body: dict, ctx: Ctx = Depends(current)):
    ctx.ws.settings = {**ctx.ws.settings, "channels_enquiry": {"message": str(body.get("message", ""))[:2000],
                                                               "at": iso(utcnow())}}
    flag_modified(ctx.ws, "settings")
    ctx.db.commit()
    return {"ok": True, "talk_to_us": True}


# ---------------------------------------------------------------- KYC (simulated provider)
def _kyc(ctx) -> dict:
    return dict(ctx.ws.settings.get("kyc") or {})


def _save_kyc(ctx, k: dict) -> dict:
    ctx.ws.settings = {**ctx.ws.settings, "kyc": k}
    flag_modified(ctx.ws, "settings")
    ctx.db.commit()
    return _kyc_status(k)


def _kyc_status(k: dict) -> dict:
    steps = [("details", k.get("details")), ("pan", k.get("pan")), ("aadhaar", k.get("aadhaar_verified"))]
    pending = next((s for s, done in steps if not done), None)
    overall = k.get("status") or ("in_progress" if any(d for _, d in steps) else "not_started")
    return {"kyc_required": True, "kyc_overall_status": overall, "pending_step": pending or (
        None if overall == "approved" else "final_submit"),
        "kyc_details_done": bool(k.get("details")), "kyc_pan_done": bool(k.get("pan")),
        "kyc_gst_done": bool(k.get("gst")), "kyc_aadhaar_done": bool(k.get("aadhaar_verified")),
        "aadhaar_verified": bool(k.get("aadhaar_verified")), "pan_on_file": bool(k.get("pan")),
        "pan_name_hint": (k.get("pan") or {}).get("name"),
        "holder_name": (k.get("details") or {}).get("holder_name"),
        "holder_email": (k.get("details") or {}).get("holder_email"),
        "business_type": (k.get("details") or {}).get("business_type"),
        "documents": k.get("documents", []), "can_buy": overall == "approved",
        "kyc_calls_blocked": False, "number_price_inr": config.NUMBER_PRICE_INR}


@router.get("/voicelink/kyc/status")
def kyc_status(ctx: Ctx = Depends(current)):
    return _kyc_status(_kyc(ctx))


@router.post("/voicelink/kyc/step1")
def kyc_step1(body: dict, ctx: Ctx = Depends(current)):
    req = ("holder_name", "holder_email", "business_type", "state", "city")
    missing = [f for f in req if not str(body.get(f) or "").strip()]
    if missing:
        raise HTTPException(422, f"missing: {', '.join(missing)}")
    if body["state"] not in KYC_LOCATIONS or body["city"] not in KYC_LOCATIONS[body["state"]]:
        raise HTTPException(422, "unsupported state/city")
    k = _kyc(ctx)
    k["details"] = {f: str(body.get(f, ""))[:200] for f in (*req, "address", "pincode", "business_name")}
    return _save_kyc(ctx, k)


@router.post("/voicelink/kyc/pan")
def kyc_pan(body: dict, ctx: Ctx = Depends(current)):
    pan = str(body.get("pan") or "").upper().strip()
    if not PAN_RE.match(pan):
        raise HTTPException(422, "invalid PAN format")
    k = _kyc(ctx)
    k["pan"] = {"last4": pan[-4:], "type": "company" if pan[3] == "C" else "individual",
                "name": str(body.get("name") or (k.get("details") or {}).get("holder_name") or "")[:200]}
    return _save_kyc(ctx, k)


@router.post("/voicelink/kyc/gst")
def kyc_gst(body: dict, ctx: Ctx = Depends(current)):
    gstin = str(body.get("gstin") or "").upper().strip()
    if not GST_RE.match(gstin):
        raise HTTPException(422, "invalid GSTIN format")
    k = _kyc(ctx)
    k["gst"] = {"gstin": gstin, "state_code": gstin[:2]}
    return _save_kyc(ctx, k)


@router.post("/voicelink/kyc/aadhaar-init")
def aadhaar_init(ctx: Ctx = Depends(current)):
    k = _kyc(ctx)
    if not k.get("details"):
        raise HTTPException(409, "complete business details first")
    k["aadhaar_request"] = secrets.token_hex(8)
    _save_kyc(ctx, k)
    # simulated DigiLocker hand-off: the UI navigates here and gets bounced straight back
    url = f"http://localhost:5173/#/numbers/kyc?type=digilocker&status=success&request_id={k['aadhaar_request']}"
    return {"request_id": k["aadhaar_request"], "redirect_url": url, "consent_url": url, "simulated": True}


@router.post("/voicelink/kyc/aadhaar-callback")
def aadhaar_callback(body: dict, ctx: Ctx = Depends(current)):
    k = _kyc(ctx)
    if not k.get("aadhaar_request") or body.get("request_id") != k["aadhaar_request"]:
        raise HTTPException(409, "unknown or stale Aadhaar request")
    k["aadhaar_verified"] = True
    k.pop("aadhaar_request")
    return _save_kyc(ctx, k)


@router.post("/voicelink/kyc/document", status_code=201)
async def kyc_document(request: Request, ctx: Ctx = Depends(current)):
    if "multipart/form-data" in request.headers.get("content-type", ""):
        form = await request.form()
        f = form.get("file")
        doc_type = str(form.get("doc_type") or "other")
        size = len(await f.read(10 * 1024 * 1024 + 1)) if f is not None and hasattr(f, "read") else 0
        if size > 10 * 1024 * 1024:
            raise HTTPException(413, "document too large")
        name = getattr(f, "filename", None) or "document"
    else:
        body = await request.json()
        doc_type, name, size = str(body.get("doc_type") or "other"), str(body.get("filename") or "document"), 0
    k = _kyc(ctx)
    doc = {"id": secrets.token_hex(6), "doc_type": doc_type[:64], "filename": name[:200], "size": size,
           "uploaded_at": iso(utcnow()), "status": "received"}
    k["documents"] = [*k.get("documents", []), doc]
    _save_kyc(ctx, k)
    return doc


@router.get("/voicelink/kyc/documents")
def kyc_documents(ctx: Ctx = Depends(current)):
    return _kyc(ctx).get("documents", [])


@router.get("/voicelink/kyc/locations")
def kyc_states(ctx: Ctx = Depends(current)):
    return [{"state": s, "cities": len(c)} for s, c in KYC_LOCATIONS.items()]


@router.get("/voicelink/kyc/locations/{state}")
def kyc_cities(state: str, ctx: Ctx = Depends(current)):
    if state not in KYC_LOCATIONS:
        raise HTTPException(404, "unknown state")
    return [{"city": c} for c in KYC_LOCATIONS[state]]


@router.post("/voicelink/kyc/final-submit")
def kyc_submit(ctx: Ctx = Depends(current)):
    k = _kyc(ctx)
    if not (k.get("details") and k.get("pan") and k.get("aadhaar_verified")):
        raise HTTPException(409, "complete details, PAN and Aadhaar first")
    k["status"], k["approved_at"] = "approved", iso(utcnow())  # simulated instant approval
    return _save_kyc(ctx, k)


@router.get("/voicelink/holders")
def holders(ctx: Ctx = Depends(current)):
    st = _kyc_status(_kyc(ctx))
    return [{"holder_name": st["holder_name"], "holder_email": st["holder_email"],
             "kyc_overall_status": st["kyc_overall_status"]}] if st["holder_name"] else []


def _inventory(state: str, city: str) -> list[dict]:
    seed = hashlib.sha256(f"{state}:{city}".encode()).hexdigest()
    out = []
    for i in range(8):
        digits = str(int(seed[i * 6:(i + 1) * 6], 16)).zfill(8)[:8]
        out.append({"did_id": f"did_{seed[:6]}{i}", "did_number": f"+9180{digits}", "state": state, "city": city,
                    "monthly_fee": config.NUMBER_PRICE_INR, "number_price_inr": config.NUMBER_PRICE_INR})
    return out


@router.get("/voicelink/inventory")
def inventory(country_code: str = "IN", state: str | None = None, city: str | None = None, ctx: Ctx = Depends(current)):
    if country_code.upper() != "IN":
        return []
    det = (_kyc(ctx).get("details") or {})
    state, city = state or det.get("state") or "Karnataka", city or det.get("city") or "Bengaluru"
    if state not in KYC_LOCATIONS or city not in KYC_LOCATIONS[state]:
        raise HTTPException(422, "unsupported state/city")
    taken = {n for (n,) in ctx.db.query(PhoneNumber.number).filter(PhoneNumber.status != "released")}
    return [d for d in _inventory(state, city) if d["did_number"] not in taken]


@router.post("/voicelink/purchase", status_code=201)
def purchase(body: dict, ctx: Ctx = Depends(current)):
    st = _kyc_status(_kyc(ctx))
    if not st["can_buy"]:
        raise HTTPException(409, "KYC must be approved before buying a number")
    did_id = str(body.get("did_id") or "")
    det = _kyc(ctx).get("details") or {}
    did = next((d for s, cities in KYC_LOCATIONS.items() for c in cities for d in _inventory(s, c)
                if d["did_id"] == did_id), None)
    if not did:
        raise HTTPException(404, "number not in inventory")
    existing = ctx.db.query(PhoneNumber).filter(PhoneNumber.number == did["did_number"],
                                                PhoneNumber.status != "released").first()
    if existing:
        if existing.workspace_id == ctx.ws.id:
            return number_out(existing)  # idempotent retry of the same purchase
        raise HTTPException(409, "number already taken")
    debit(ctx.db, ctx.ws.id, config.NUMBER_PRICE_INR * 100, "number", f"Business number {did['did_number']} (30 days)",
          ref_id=f"{did_id}:{utcnow():%Y%m}")
    n = PhoneNumber(workspace_id=ctx.ws.id, number=did["did_number"], label=det.get("business_name") or "Business line",
                    monthly_fee=config.NUMBER_PRICE_INR, renews_on=utcnow() + timedelta(days=30))
    ctx.db.add(n)
    ctx.db.commit()
    return number_out(n)
