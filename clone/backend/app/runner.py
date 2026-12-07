"""Background worker: paces campaigns (calling hours, concurrency, retries) and fires due scheduled calls."""
import asyncio
import logging
import time

from sqlalchemy import or_, text

from . import config
from .db import IS_POSTGRES, SessionLocal, engine
from .events import hub
from .live_calls import reconcile_stale
from .models import Call, Campaign, Contact, Employee, ScheduledCall, Workspace, utcnow
from .providers.telephony import telephony_name
from .services import create_call, run_call, within_calling_hours
from .util import aware

log = logging.getLogger("runner")
_tasks: set[asyncio.Task] = set()


def spawn(call_id: str, business_name: str = "") -> None:
    t = asyncio.get_running_loop().create_task(run_call(call_id, business_name))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


def recover() -> None:
    """After a restart nothing simulated is in flight: release rows a dead process left mid-call. Live provider
    calls (Exotel) are left alone: the provider still reports their end by webhook, and live_calls.reconcile_stale
    asks its API about any whose webhook never comes."""
    with SessionLocal() as db:
        live = (Call.provider == "exotel") & (Call.is_web_call.is_(False)) & Call.provider_call_id.isnot(None)
        db.query(Call).filter(Call.status.in_(["queued", "ringing", "in_progress"]), ~live).update(
            {"status": "failed", "error": "interrupted"}, synchronize_session=False)
        db.query(Contact).filter_by(status="calling").update({"status": "pending"}, synchronize_session=False)
        db.query(ScheduledCall).filter_by(status="calling").update({"status": "pending"}, synchronize_session=False)
        db.commit()


def _emit_campaign(c: Campaign):
    hub.publish(c.workspace_id, "campaign.updated", {"id": c.id, "status": c.status, "paused_reason": c.paused_reason})


def tick() -> list[tuple[str, str]]:
    """One scheduling pass. Returns (call_id, business_name) pairs to start."""
    now = utcnow()
    start: list[tuple[str, str]] = []
    with SessionLocal() as db:
        for camp in db.query(Campaign).filter_by(status="scheduled").all():
            if camp.scheduled_at and aware(camp.scheduled_at) <= now:
                camp.status, camp.launched_at = "running", now
                _emit_campaign(camp)
        db.commit()

        for camp in db.query(Campaign).filter_by(status="running").all():
            ws = db.get(Workspace, camp.workspace_id)
            emp = db.get(Employee, camp.employee_id)
            open_q = db.query(Contact).filter(Contact.campaign_id == camp.id,
                                              Contact.status.in_(["pending", "retry", "calling"]))
            if open_q.count() == 0:
                camp.status, camp.completed_at = "completed", now
                _emit_campaign(camp)
                continue
            if ws.balance_paise <= 0:
                camp.status, camp.paused_reason = "paused", "insufficient_credits"
                _emit_campaign(camp)
                continue
            if not emp or emp.status == "archived":
                camp.status, camp.paused_reason = "paused", "employee_unavailable"
                _emit_campaign(camp)
                continue
            if not within_calling_hours(camp.calling_window, camp.timezone, camp.calling_days, now):
                continue
            slots = camp.concurrency - open_q.filter(Contact.status == "calling").count()
            if slots <= 0:
                continue
            due = (db.query(Contact)
                   .filter(Contact.campaign_id == camp.id,
                           or_(Contact.status == "pending",
                               (Contact.status == "retry") & (Contact.next_attempt_at <= now)))
                   .order_by(Contact.priority.desc(), Contact.created_at, Contact.id).limit(slots).all())
            for ct in due:
                ct.status = "calling"
                call = create_call(db, ws_id=ws.id, emp=emp, to=ct.phone, source="bulk", name=ct.name,
                                   campaign_id=camp.id, contact_id=ct.id, attempt=ct.attempts + 1, pre_call=ct.vars)
                start.append((call.id, ws.name))
        db.commit()

        for sc in (db.query(ScheduledCall).filter(ScheduledCall.status == "pending", ScheduledCall.run_at <= now)
                   .order_by(ScheduledCall.run_at).limit(50).all()):
            emp = db.get(Employee, sc.employee_id)
            ws = db.get(Workspace, sc.workspace_id)
            if not emp or emp.status == "archived":
                sc.status = "cancelled"
                continue
            sc.status = "calling"
            call = create_call(db, ws_id=ws.id, emp=emp, to=sc.phone, source=sc.source, name=sc.name,
                               lead_id=sc.lead_id, campaign_id=sc.campaign_id, attempt=sc.attempts + 1, pre_call=sc.vars)
            sc.call_id = call.id
            start.append((call.id, ws.name))
        db.commit()
    return start


RECONCILE_EVERY_S = 60.0
RUNNER_LOCK_KEY = 0x76647275  # "vdru": Postgres advisory lock id for the scheduler


class Leadership:
    """Which worker runs the scheduler. With several API workers on Postgres, each would otherwise pick the same
    due contacts and `recover()` would fail calls other workers are running. The leader holds a session-level
    advisory lock on a dedicated connection; if its process dies the connection drops, the lock is released, and
    another worker takes over on its next tick. SQLite deployments are single-process, so they always lead."""

    def __init__(self, key: int = RUNNER_LOCK_KEY):
        self.key, self.conn = key, None

    def acquire(self) -> bool:
        if not IS_POSTGRES:
            return True
        if self.conn is not None:
            try:
                self.conn.exec_driver_sql("SELECT 1")
                self.conn.rollback()
                return True
            except Exception:  # connection lost: so is the lock
                log.warning("runner lost its leader connection")
                self.release()
        try:
            conn = engine.connect()
        except Exception:
            log.exception("runner could not connect to elect a leader")
            return False
        try:
            got = conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": self.key}).scalar()
            conn.rollback()  # session-level lock outlives the transaction; don't sit idle in one
        except Exception:
            conn.invalidate()
            conn.close()
            return False
        if got:
            self.conn = conn
            return True
        conn.close()
        return False

    def release(self) -> None:
        conn, self.conn = self.conn, None
        if conn is None:
            return
        try:  # discard the DB connection itself: a pooled connection would keep holding the lock
            conn.invalidate()
            conn.close()
        except Exception:
            pass


async def run_forever() -> None:
    hub.loop = asyncio.get_running_loop()
    leader, leading = Leadership(), False
    last_reconcile = 0.0
    try:
        while True:
            if not leader.acquire():  # another worker schedules; check again next tick in case it died
                leading = False
                await asyncio.sleep(config.RUNNER_TICK_S)
                continue
            if not leading:  # just became the scheduler: release rows a dead process left mid-call
                leading = True
                log.info("this worker runs the scheduler")
                recover()
            try:
                for call_id, biz in tick():
                    spawn(call_id, biz)
            except Exception:
                log.exception("runner tick failed")
            if telephony_name() == "exotel" and time.monotonic() - last_reconcile >= RECONCILE_EVERY_S:
                last_reconcile = time.monotonic()
                try:
                    await asyncio.to_thread(reconcile_stale)
                except Exception:
                    log.exception("live call reconcile failed")
            await asyncio.sleep(config.RUNNER_TICK_S)
    finally:
        leader.release()


def start_now(call_id: str, business_name: str = "") -> None:
    """Start a call immediately from a sync endpoint (threadpool) or the loop itself."""
    if hub.loop is None:
        raise RuntimeError("worker loop not running")
    try:
        if asyncio.get_running_loop() is hub.loop:
            return spawn(call_id, business_name)
    except RuntimeError:
        pass
    hub.loop.call_soon_threadsafe(spawn, call_id, business_name)
