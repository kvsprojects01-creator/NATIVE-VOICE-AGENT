"""Wallet, top-ups (Razorpay-shaped, simulated unless keys are set), ledger views, invoices.

Money path: POST order (idempotent per Idempotency-Key) -> gateway checkout -> POST verify (signature checked
when RAZORPAY_KEY_SECRET is set) and/or the signed gateway webhook -> credit exactly once
(ledger row unique on (workspace, 'topup', order_id)). GET /billing/reconciliation proves ledger == balance.
"""
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from .. import analytics, config
from ..db import get_db
from ..models import Call, Payment, PaymentEvent, Transaction, Workspace, utcnow
from ..security import Ctx, current
from ..services import IST, credit
from ..util import inr, iso, owned, row

router = APIRouter(tags=["billing"])
GST = config.GST_RATE_PCT


def _rates():
    return {"smallest_per_min": config.RATE_PER_MIN["standard"], "cartesia_per_min": config.RATE_PER_MIN["premium"],
            "standard_per_min": config.RATE_PER_MIN["standard"], "premium_per_min": config.RATE_PER_MIN["premium"]}


@router.get("/billing")
def billing(ctx: Ctx = Depends(current)):
    week_ago = utcnow() - timedelta(days=7)
    spent7 = -(ctx.db.query(func.coalesce(func.sum(Transaction.amount_paise), 0))
               .filter(Transaction.workspace_id == ctx.ws.id, Transaction.amount_paise < 0,
                       Transaction.created_at >= week_ago).scalar())
    daily = spent7 / 7
    spent30 = -(ctx.db.query(func.coalesce(func.sum(Transaction.amount_paise), 0))
                .filter(Transaction.workspace_id == ctx.ws.id, Transaction.amount_paise < 0,
                        Transaction.created_at >= utcnow() - timedelta(days=30)).scalar())
    return {"credits_balance": inr(ctx.ws.balance_paise), "balance_inr": inr(ctx.ws.balance_paise),
            "inr_per_credit": 1, "credit_rate_per_min": config.RATE_PER_MIN["standard"], **_rates(),
            "number_price_inr": config.NUMBER_PRICE_INR, "gst_rate_pct": GST, "plan": ctx.ws.plan,
            "runway_days": round(ctx.ws.balance_paise / daily, 1) if daily else None,
            "spend_7d_inr": inr(spent7), "spend_30d_inr": inr(spent30),
            "free_credits": config.FREE_CREDITS, "settings": _settings(ctx.ws)}


@router.get("/wallet")
def wallet(ctx: Ctx = Depends(current)):
    return {"balance_inr": inr(ctx.ws.balance_paise), "credits_balance": inr(ctx.ws.balance_paise)}


# ---------------------------------------------------------------- top-ups
class OrderIn(BaseModel):
    amount_inr: int = Field(ge=100, le=200000, description="credits to add (₹, excl. GST)")


def _order_out(p: Payment) -> dict:
    base = round(p.amount_paise / (1 + GST / 100))
    return {"order_id": p.order_id, "key_id": config.RAZORPAY_KEY_ID, "amount_paise": p.amount_paise,
            "currency": "INR", "status": p.status, "credits": inr(base), "base_inr": inr(base),
            "tax_inr": inr(p.amount_paise - base), "total_inr": inr(p.amount_paise),
            "simulated": not config.RAZORPAY_KEY_SECRET}


def create_order(ctx: Ctx, body: OrderIn, idem_key: str | None) -> dict:
    if idem_key:
        prior = ctx.db.query(Payment).filter_by(workspace_id=ctx.ws.id, idempotency_key=idem_key[:128]).first()
        if prior:
            return _order_out(prior)
    total = body.amount_inr * 100 * (100 + GST) // 100
    # shortcut: a live integration creates the order via Razorpay's Orders API and stores its id
    p = Payment(workspace_id=ctx.ws.id, order_id="order_" + secrets.token_hex(10), amount_paise=total,
                idempotency_key=idem_key[:128] if idem_key else None)
    ctx.db.add(p)
    ctx.db.commit()
    return _order_out(p)


def _signature_ok(order_id: str, payment_id: str, signature: str) -> bool:
    expected = hmac.new(config.RAZORPAY_KEY_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256)
    return hmac.compare_digest(expected.hexdigest(), signature or "")


def fulfil(db: Session, p: Payment, payment_id: str) -> Payment:
    """Mark paid and credit once. Safe to call from verify and webhook, in any order, any number of times."""
    if p.status != "paid":
        p.status, p.provider_payment_id, p.paid_at = "paid", payment_id, utcnow()
        db.commit()
    base = round(p.amount_paise / (1 + GST / 100))
    credit(db, p.workspace_id, base, "topup", f"Added {inr(base)} credits", ref_id=p.order_id)
    return p


def verify(ctx: Ctx, body: dict) -> dict:
    order_id = body.get("razorpay_order_id") or body.get("order_id")
    p = ctx.db.query(Payment).filter_by(order_id=str(order_id or ""), workspace_id=ctx.ws.id).first()
    if not p:
        raise HTTPException(404, "Order not found")
    payment_id = body.get("razorpay_payment_id") or f"pay_sim_{secrets.token_hex(8)}"
    if config.RAZORPAY_KEY_SECRET and not _signature_ok(p.order_id, payment_id, body.get("razorpay_signature")):
        p.status = "failed" if p.status == "created" else p.status
        ctx.db.commit()
        raise HTTPException(400, "Payment signature mismatch")
    fulfil(ctx.db, p, p.provider_payment_id or payment_id)
    analytics.capture(ctx.user.id, "credits_added", {"amount_inr": inr(p.amount_paise)})
    ctx.db.refresh(ctx.ws)
    return {**_order_out(p), "credits_balance": inr(ctx.ws.balance_paise)}


@router.post("/wallet/topup/order", status_code=201)
@router.post("/billing/orders", status_code=201)
def topup_order(body: OrderIn, idempotency_key: str | None = Header(None), ctx: Ctx = Depends(current)):
    return create_order(ctx, body, idempotency_key)


@router.post("/wallet/topup/verify")
def topup_verify(body: dict, ctx: Ctx = Depends(current)):
    return verify(ctx, body)


@router.post("/billing/orders/{order_id}/confirm")
def topup_confirm(order_id: str, body: dict | None = None, ctx: Ctx = Depends(current)):
    return verify(ctx, {**(body or {}), "order_id": order_id})


@router.post("/billing/razorpay/webhook")
async def razorpay_webhook(request: Request, db: Session = Depends(get_db)):
    """Gateway webhook = source of truth for captures the browser never reported (closed tab)."""
    if not config.RAZORPAY_WEBHOOK_SECRET:
        raise HTTPException(503, "webhook secret not configured")
    raw = await request.body()
    sig = request.headers.get("x-razorpay-signature", "")
    expected = hmac.new(config.RAZORPAY_WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(400, "bad signature")
    event = json.loads(raw)
    event_id = request.headers.get("x-razorpay-event-id") or hashlib.sha256(raw).hexdigest()
    if db.get(PaymentEvent, event_id):
        return {"ok": True, "duplicate": True}
    if event.get("event") in ("payment.captured", "order.paid"):
        ent = event.get("payload", {}).get("payment", {}).get("entity", {})
        p = db.query(Payment).filter_by(order_id=ent.get("order_id", "")).first()
        if p:
            fulfil(db, p, ent.get("id") or "pay_webhook")
    db.add(PaymentEvent(id=event_id, kind=str(event.get("event"))[:64], payload=event))
    db.commit()  # recorded after processing: a crash before this replays safely (fulfil is idempotent)
    return {"ok": True}


# ---------------------------------------------------------------- views
def _page(q, limit, offset, fmt):
    total = q.count()
    rows = q.offset(offset).limit(limit).all()
    return {"rows": [fmt(r) for r in rows], "total": total, "has_more": offset + len(rows) < total}


def _payment_out(p: Payment) -> dict:
    return {**row(p, exclude=("workspace_id", "amount_paise", "idempotency_key")), **_order_out(p),
            "payment_id": p.provider_payment_id, "amount_inr": inr(p.amount_paise), "invoice_available": p.status == "paid"}


@router.get("/billing/payments")
def payments(limit: int = Query(20, ge=1, le=200), offset: int = Query(0, ge=0), employee_id: str | None = None,
             ctx: Ctx = Depends(current)):
    q = ctx.db.query(Payment).filter_by(workspace_id=ctx.ws.id).order_by(Payment.created_at.desc())
    return _page(q, limit, offset, _payment_out)


def _tx_out(t: Transaction) -> dict:
    return {**row(t, exclude=("workspace_id", "amount_paise", "balance_after_paise")),
            "amount_inr": inr(t.amount_paise), "balance_after_inr": inr(t.balance_after_paise), "type": t.kind}


@router.get("/billing/transactions")
def transactions(limit: int = Query(25, ge=1, le=500), offset: int = Query(0, ge=0), employee_id: str | None = None,
                 ctx: Ctx = Depends(current)):
    q = ctx.db.query(Transaction).filter_by(workspace_id=ctx.ws.id)
    if employee_id:
        q = q.filter_by(employee_id=employee_id)
    return _page(q.order_by(Transaction.created_at.desc(), Transaction.id), limit, offset, _tx_out)


@router.get("/billing/usage")
def usage(days: int = Query(30, ge=1, le=366), employee_id: str | None = None, ctx: Ctx = Depends(current)):
    since = utcnow() - timedelta(days=days)
    q = ctx.db.query(Call).filter(Call.workspace_id == ctx.ws.id, Call.status == "completed", Call.created_at >= since)
    if employee_id:
        q = q.filter(Call.employee_id == employee_id)
    by_day: dict[str, dict] = {}
    for c in q:
        d = c.created_at.replace(tzinfo=timezone.utc).astimezone(IST).date().isoformat()
        b = by_day.setdefault(d, {"date": d, "calls": 0, "minutes": 0.0, "cost_inr": 0.0})
        b["calls"] += 1
        b["minutes"] = round(b["minutes"] + c.duration_s / 60, 2)
        b["cost_inr"] = round(b["cost_inr"] + c.cost_paise / 100, 2)
    tq = ctx.db.query(Transaction.kind, func.sum(Transaction.amount_paise)).filter(
        Transaction.workspace_id == ctx.ws.id, Transaction.created_at >= since, Transaction.amount_paise < 0)
    if employee_id:
        tq = tq.filter(Transaction.employee_id == employee_id)
    by_type = {k: inr(-v) for k, v in tq.group_by(Transaction.kind).all()}
    rows = sorted(by_day.values(), key=lambda r: r["date"])
    return {"days": days, "total_calls": sum(r["calls"] for r in rows),
            "total_minutes": round(sum(r["minutes"] for r in rows), 2),
            "calls_count": sum(r["calls"] for r in rows), "calls_minutes": round(sum(r["minutes"] for r in rows), 2),
            "total_cost_inr": round(sum(r["cost_inr"] for r in rows), 2), "spend_inr": round(sum(by_type.values()), 2),
            "by_day": rows, "by_type": by_type}


@router.get("/billing/statement")
def statement(days: int | None = Query(None, ge=1, le=366), year: int | None = None, month: int | None = None,
              date_from: str | None = Query(None, alias="from"), date_to: str | None = Query(None, alias="to"),
              ctx: Ctx = Depends(current)):
    if date_from or date_to:  # IST calendar dates, both inclusive
        try:
            end = datetime.combine(datetime.fromisoformat(date_to).date(), datetime.min.time(), IST) + timedelta(days=1) \
                if date_to else utcnow()
            start = datetime.combine(datetime.fromisoformat(date_from).date(), datetime.min.time(), IST) \
                if date_from else end - timedelta(days=30)
        except ValueError:
            raise HTTPException(422, "from/to must be YYYY-MM-DD")
        if start >= end or end - start > timedelta(days=366):
            raise HTTPException(422, "from must be before to, within 366 days")
    elif year and month:
        if not 1 <= month <= 12:
            raise HTTPException(422, "month must be 1..12")
        start = datetime(year, month, 1, tzinfo=IST)
        end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=IST)
    else:
        end = utcnow()
        start = end - timedelta(days=days or 30)
    base = ctx.db.query(Transaction).filter(Transaction.workspace_id == ctx.ws.id)
    opening = base.filter(Transaction.created_at < start).with_entities(
        func.coalesce(func.sum(Transaction.amount_paise), 0)).scalar()
    txs = base.filter(Transaction.created_at >= start, Transaction.created_at < end).order_by(Transaction.created_at).all()
    by_type: dict[str, int] = {}
    for t in txs:
        by_type[t.kind] = by_type.get(t.kind, 0) + t.amount_paise
    added = sum(t.amount_paise for t in txs if t.amount_paise > 0)
    spent = -sum(t.amount_paise for t in txs if t.amount_paise < 0)
    return {"period_start": iso(start), "period_end": iso(end), "opening_balance_inr": inr(opening),
            "closing_balance_inr": inr(opening + added - spent), "topup_inr": inr(added), "spend_inr": inr(spent),
            "by_type": {k: inr(v) for k, v in by_type.items()}, "rows": [_tx_out(t) for t in txs]}


@router.get("/billing/reconciliation")
def reconciliation(ctx: Ctx = Depends(current)):
    """Ledger must equal balance, and every paid order must have exactly its top-up row."""
    ledger = ctx.db.query(func.coalesce(func.sum(Transaction.amount_paise), 0)).filter_by(workspace_id=ctx.ws.id).scalar()
    paid = ctx.db.query(Payment).filter_by(workspace_id=ctx.ws.id, status="paid").all()
    topups = {t.ref_id: t.amount_paise for t in ctx.db.query(Transaction).filter_by(workspace_id=ctx.ws.id, kind="topup")}
    missing = [p.order_id for p in paid if p.order_id not in topups]
    return {"balance_inr": inr(ctx.ws.balance_paise), "ledger_inr": inr(ledger),
            "drift_inr": inr(ctx.ws.balance_paise - ledger), "paid_orders": len(paid),
            "paid_orders_without_credit": missing, "ok": ledger == ctx.ws.balance_paise and not missing}


def _pdf(lines: list[str]) -> bytes:
    """Minimal single-page PDF (Helvetica, ASCII text)."""
    text = "BT /F1 11 Tf 50 790 Td 14 TL " + " ".join(
        "(" + l.encode("ascii", "replace").decode().replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '"
        for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(text)} >>\nstream\n{text}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


@router.get("/billing/invoice/{payment_id}")
def invoice(payment_id: str, ctx: Ctx = Depends(current)):
    p = ctx.db.query(Payment).filter(Payment.workspace_id == ctx.ws.id,
                                     (Payment.id == payment_id) | (Payment.order_id == payment_id)).first()
    if not p or p.status != "paid":
        raise HTTPException(404, "Invoice not available")
    o, s = _order_out(p), _settings(ctx.ws)
    lines = ["TAX INVOICE", "", f"Invoice: INV-{p.order_id[-10:].upper()}", f"Date: {iso(p.paid_at)}",
             f"Billed to: {s.get('billing_legal_name') or ctx.ws.name}", f"GSTIN: {s.get('billing_gstin') or '-'}",
             f"Address: {s.get('billing_address') or '-'}", "",
             f"Prepaid call credits ({o['credits']} credits)      INR {o['base_inr']:.2f}",
             f"GST @ {GST}%                                       INR {o['tax_inr']:.2f}",
             f"Total paid                                         INR {o['total_inr']:.2f}", "",
             f"Payment reference: {p.provider_payment_id}", "This is a simulated invoice from a development build."]
    return Response(_pdf(lines), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="invoice-{p.id}.pdf"'})


# ---------------------------------------------------------------- settings / setup call
SETTING_KEYS = ("billing_legal_name", "billing_gstin", "billing_address", "billing_state_code",
                "low_balance_alert_inr", "invoice_email")


def _settings(ws: Workspace) -> dict:
    return {k: (ws.settings.get("billing") or {}).get(k) for k in SETTING_KEYS}


@router.get("/billing/settings")
def get_settings(ctx: Ctx = Depends(current)):
    return _settings(ctx.ws)


@router.patch("/billing/settings")
def patch_settings(body: dict, ctx: Ctx = Depends(current)):
    from .numbers import GST_RE
    upd = {k: body[k] for k in SETTING_KEYS if k in body}
    if upd.get("billing_gstin") and not GST_RE.match(str(upd["billing_gstin"]).upper()):
        raise HTTPException(422, "invalid GSTIN")
    for k, v in upd.items():
        if isinstance(v, str) and len(v) > 500:
            raise HTTPException(422, f"{k} too long")
    ctx.ws.settings = {**ctx.ws.settings, "billing": {**(ctx.ws.settings.get("billing") or {}), **upd}}
    flag_modified(ctx.ws, "settings")
    ctx.db.commit()
    return _settings(ctx.ws)


@router.get("/billing/setup-call")
def get_setup_call(ctx: Ctx = Depends(current)):
    return ctx.ws.settings.get("setup_call") or {"requested": False}


@router.post("/billing/setup-call", status_code=201)
def post_setup_call(body: dict, ctx: Ctx = Depends(current)):
    req = {"requested": True, "status": "scheduled", "phone": str(body.get("phone") or "")[:20],
           "preferred_time": str(body.get("preferred_time") or "")[:100], "notes": str(body.get("notes") or "")[:1000],
           "requested_at": iso(utcnow())}
    ctx.ws.settings = {**ctx.ws.settings, "setup_call": req}
    flag_modified(ctx.ws, "settings")
    ctx.db.commit()
    return req
