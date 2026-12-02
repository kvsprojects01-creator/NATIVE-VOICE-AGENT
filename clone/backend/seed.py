"""Seed a demo workspace: demo@example.com / demo1234. Idempotent: does nothing if the demo user exists.

Run: .venv/bin/python seed.py   (uses DATABASE_URL like the app; conversations always use the simulator)
"""
import random
import sys
from datetime import timedelta

from app.db import Base, SessionLocal, engine
from app.models import (Call, Campaign, Contact, Employee, InboundMessage, Lead, Payment, PhoneNumber, User,
                        utcnow)
from app.providers.voice_ai import SimLLM, SimSTT, SimTTS, FailoverChain, VoiceEngine
from app.routers.auth import create_account
from app.services import _upsert_lead, call_cost_paise, credit, debit, next_callback_at

EMAIL, PASSWORD = "demo@example.com", "demo1234"
NAMES = ["Aarti Sharma", "Rohit Verma", "Sneha Reddy", "Vikas Gupta", "Pooja Nair", "Arjun Mehta", "Kavya Iyer",
         "Rahul Singh", "Divya Menon", "Sanjay Patil", "Neha Joshi", "Karan Malhotra", "Meena Pillai", "Amit Kumar",
         "Ritu Bansal", "Suresh Rao", "Anjali Desai", "Manoj Yadav", "Priya Kapoor", "Deepak Chauhan"]


def _sim_engine() -> VoiceEngine:
    """Simulator-only chains so seeding never calls a paid API even when keys are set."""
    return VoiceEngine(stt=FailoverChain("stt", [SimSTT()], 5), llm=FailoverChain("llm", [SimLLM()], 5),
                       tts_factory=lambda *a, **k: FailoverChain("tts", [SimTTS()], 5))


def _finish(db, engine_, call: Call, emp: Employee, biz: str, when) -> None:
    conv = engine_.converse(employee={"name": emp.name, "language": emp.language, "script": emp.script,
                                      "welcome_message": emp.welcome_message, "variables": emp.variables,
                                      "tier": emp.tier}, contact={"name": call.pre_call.get("name", "")},
                            seed=call.id, business_name=biz)
    call.status, call.outcome, call.duration_s = "completed", conv.outcome, conv.duration_s
    call.transcript, call.captured, call.summary, call.sentiment = conv.transcript, conv.captured, conv.summary, conv.sentiment
    call.provider_trace, call.ended_by = conv.provider_trace, conv.ended_by
    call.started_at, call.ended_at, call.created_at = when, when + timedelta(seconds=conv.duration_s), when
    if conv.outcome == "callback":
        call.callback_at = next_callback_at()
    call.cost_paise = debit(db, call.workspace_id, call_cost_paise(conv.duration_s, call.tier), "call",
                            f"Call to {call.to_number} ({conv.duration_s}s)", cap=True, ref_id=call.id,
                            employee_id=emp.id, minutes=round(conv.duration_s / 60, 2))
    lead = _upsert_lead(db, call)
    lead.created_at = when - timedelta(minutes=5)
    db.commit()


def seed() -> bool:
    Base.metadata.create_all(engine)
    rnd = random.Random(42)
    eng = _sim_engine()
    with SessionLocal() as db:
        if db.query(User).filter_by(email=EMAIL).first():
            print("demo user already exists; nothing to do")
            return False
        user, ws = create_account(db, EMAIL, PASSWORD, "Demo Owner", "Sunrise Realty")
        now = utcnow()

        # starting credits: a paid top-up of ₹1000 (+GST) on top of the welcome bonus
        pay = Payment(workspace_id=ws.id, order_id="order_seed_demo_0001", amount_paise=118000, status="paid",
                      provider_payment_id="pay_seed_demo_0001", paid_at=now - timedelta(days=8),
                      created_at=now - timedelta(days=8))
        db.add(pay)
        db.commit()
        credit(db, ws.id, 100000, "topup", "Added 1000.0 credits", ref_id=pay.order_id)

        sales = Employee(workspace_id=ws.id, name="Priya", role="Sales follow-up for new property enquiries",
                         channel="bulk", language="Hindi", voice_id="P02", tier="standard", status="active",
                         is_published=True, has_unpublished_changes=False, published_at=now - timedelta(days=9),
                         welcome_message="Namaste! Main Priya, Sunrise Realty se baat kar rahi hoon.",
                         script="Confirm the caller enquired about a 2BHK flat.\nAsk their budget and preferred area.\n"
                                "Offer a site visit this weekend.",
                         variables=[{"key": "budget", "label": "Budget"}, {"key": "city", "label": "Preferred city"},
                                    {"key": "visit_slot", "label": "Site visit slot"}])
        reception = Employee(workspace_id=ws.id, name="Arjun", role="Answers inbound calls on the business line",
                             channel="inbound", language="English", voice_id="P10", tier="premium", status="active",
                             is_published=True, has_unpublished_changes=False, published_at=now - timedelta(days=9),
                             script="Greet the caller and ask how you can help.\nTake a message for the owner if needed.",
                             variables=[{"key": "caller_name", "label": "Caller name"}])
        db.add_all([sales, reception])
        db.commit()

        num = PhoneNumber(workspace_id=ws.id, number="+918049150001", label="Sunrise main line",
                          assigned_employee_id=reception.id, bought_at=now - timedelta(days=8),
                          renews_on=now + timedelta(days=22))
        db.add(num)
        db.commit()
        reception.number_id = num.id
        db.commit()

        camp = Campaign(workspace_id=ws.id, employee_id=sales.id, name="Diwali 2BHK enquiries", status="paused", calling_window="09:00-21:00",
                        paused_reason="user", concurrency=2, launched_at=now - timedelta(days=6),
                        created_at=now - timedelta(days=7))
        db.add(camp)
        db.commit()
        contacts = [Contact(campaign_id=camp.id, workspace_id=ws.id, phone=f"+9198{rnd.randint(10000000, 99999999)}",
                            name=n, vars={"source": rnd.choice(["99acres", "MagicBricks", "Website"])})
                    for n in NAMES]
        db.add_all(contacts)
        db.commit()

        for i, ct in enumerate(contacts[:14]):  # 14 called, 6 still waiting
            when = now - timedelta(days=6 - i // 3, hours=rnd.randint(0, 5), minutes=rnd.randint(0, 59))
            call = Call(workspace_id=ws.id, employee_id=sales.id, campaign_id=camp.id, contact_id=ct.id,
                        to_number=ct.phone, from_number="+918000000000", source="bulk", tier=sales.tier,
                        pre_call={"name": ct.name, **ct.vars})
            db.add(call)
            db.flush()
            _finish(db, eng, call, sales, ws.name, when)
            ct.attempts, ct.last_outcome, ct.last_call_id, ct.status = 1, call.outcome, call.id, "completed"
        db.commit()

        callers = [("+919845012345", "Ramesh"), ("+919900112233", "Lakshmi"), ("+918123456789", "Imran"),
                   ("+919731234567", "")]
        for j, (phone, name) in enumerate(callers):
            when = now - timedelta(days=3 - j, hours=2)
            call = Call(workspace_id=ws.id, employee_id=reception.id, direction="inbound", source="inbound",
                        from_number=phone, to_number=num.number, tier=reception.tier, pre_call={"name": name})
            db.add(call)
            db.flush()
            if j == 3:  # a missed call
                call.status, call.outcome, call.created_at, call.ended_by = "completed", "no_answer", when, "network"
                db.commit()
                continue
            _finish(db, eng, call, reception, ws.name, when)

        msgs = [("+919845012345", "Ramesh", "Wants a callback about the Whitefield 3BHK price."),
                ("+919900112233", "Lakshmi", "Asked if the sample flat is open on Sunday."),
                ("+918123456789", "Imran", "Please share the brochure on WhatsApp.")]
        for k, (phone, name, text) in enumerate(msgs):
            db.add(InboundMessage(workspace_id=ws.id, employee_id=reception.id, from_number=phone, caller_name=name,
                                  message=text, status="done" if k == 2 else "open",
                                  created_at=now - timedelta(days=2 - k)))
        db.add(Lead(workspace_id=ws.id, employee_id=sales.id, phone="+919812300000", name="Walk-in: Farah Khan",
                    source="manual", status="new", priority="normal", fields={"note": "Met at site office"}))
        db.commit()
        db.refresh(ws)
        print(f"seeded {EMAIL} / {PASSWORD}: workspace {ws.name}, balance ₹{ws.balance_paise / 100:.2f}, "
              f"{db.query(Call).filter_by(workspace_id=ws.id).count()} calls, "
              f"{db.query(Lead).filter_by(workspace_id=ws.id).count()} leads")
        return True


if __name__ == "__main__":
    seed()
    sys.exit(0)
