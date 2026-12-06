"""ORM models. Money is stored as integer paise (1 credit = ₹1 = 100 paise) to avoid float drift."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _id():
    return mapped_column(String(32), primary_key=True, default=new_id)


def _ws():
    return mapped_column(String(32), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)


def _created():
    return mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _id()
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    name: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = _created()


class RefreshToken(Base):
    """Server-side record of an issued refresh JWT (its `jti`). Only a sha256 of the token is stored.

    Every /auth/refresh revokes the presented token and issues its successor in the same `family_id` (one family =
    one sign-in session). Presenting an already-revoked token means it was copied, so the whole family is revoked.
    """
    __tablename__ = "refresh_tokens"
    id: Mapped[str] = _id()  # = the JWT's jti
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    family_id: Mapped[str] = mapped_column(String(32), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = _created()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = _id()
    owner_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    plan: Mapped[str] = mapped_column(String(32), default="payg")
    balance_paise: Mapped[int] = mapped_column(Integer, default=0)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)  # billing details, kyc, setup-call
    created_at: Mapped[datetime] = _created()


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(200), default="")
    channel: Mapped[str] = mapped_column(String(16), default="bulk")  # instant|bulk|inbound
    language: Mapped[str] = mapped_column(String(32), default="Hindi")
    extra_languages: Mapped[list] = mapped_column(JSON, default=list)
    voice_id: Mapped[str] = mapped_column(String(32), default="P01")
    tier: Mapped[str] = mapped_column(String(16), default="standard")  # standard|premium
    welcome_message: Mapped[str] = mapped_column(Text, default="")
    script: Mapped[str] = mapped_column(Text, default="")
    agent_information: Mapped[str] = mapped_column(Text, default="")
    sections: Mapped[list] = mapped_column(JSON, default=list)
    variables: Mapped[list] = mapped_column(JSON, default=list)  # capture variables
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # dialer/inbound/outcome/pre-vars/actions/calendar
    lead_webhook: Mapped[dict] = mapped_column(JSON, default=dict)
    webhook_slug: Mapped[str | None] = mapped_column(String(64), unique=True, index=True, nullable=True)
    number_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|active|inactive|archived
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    has_unpublished_changes: Mapped[bool] = mapped_column(Boolean, default=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class EmployeeVersion(Base):
    __tablename__ = "employee_versions"
    id: Mapped[str] = _id()
    employee_id: Mapped[str] = mapped_column(String(32), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = _created()


class Knowledge(Base):
    __tablename__ = "knowledge"
    id: Mapped[str] = _id()
    employee_id: Mapped[str] = mapped_column(String(32), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="fact")
    text: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(64), default="general")
    source: Mapped[str] = mapped_column(String(32), default="text")
    created_at: Mapped[datetime] = _created()


class CustomApi(Base):
    __tablename__ = "custom_apis"
    id: Mapped[str] = _id()
    employee_id: Mapped[str] = mapped_column(String(32), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="http")  # http|whatsapp
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    method: Mapped[str] = mapped_column(String(8), default="POST")
    url: Mapped[str] = mapped_column(String(2000), default="")
    headers: Mapped[dict] = mapped_column(JSON, default=dict)
    body_template: Mapped[str] = mapped_column(Text, default="")
    trigger: Mapped[str] = mapped_column(String(32), default="during_call")
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created()


class Delivery(Base):
    """Outbound webhook fired on call completion."""
    __tablename__ = "deliveries"
    id: Mapped[str] = _id()
    employee_id: Mapped[str] = mapped_column(String(32), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120), default="Webhook")
    url: Mapped[str] = mapped_column(String(2000))
    secret: Mapped[str] = mapped_column(String(128))
    events: Mapped[list] = mapped_column(JSON, default=lambda: ["call.completed"])
    outcomes: Mapped[list] = mapped_column(JSON, default=list)  # empty = all outcomes
    include_transcript: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _created()


class WebhookEvent(Base):
    """Inbound lead-webhook hits (intake log)."""
    __tablename__ = "webhook_events"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    employee_id: Mapped[str] = mapped_column(String(32), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16))  # accepted|rejected|test
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    lead_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = _created()


class Campaign(Base):
    __tablename__ = "campaigns"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    employee_id: Mapped[str] = mapped_column(String(32), ForeignKey("employees.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="draft")  # draft|scheduled|running|paused|completed|cancelled
    calling_window: Mapped[str | None] = mapped_column(String(16), nullable=True)  # null = any time
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    calling_days: Mapped[list | None] = mapped_column(JSON, nullable=True)  # ["mon",..] or null = every day
    concurrency: Mapped[int] = mapped_column(Integer, default=2)
    retry_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    retry_gap_min: Mapped[int] = mapped_column(Integer, default=60)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    launched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = _created()


class Contact(Base):
    __tablename__ = "contacts"
    id: Mapped[str] = _id()
    campaign_id: Mapped[str] = mapped_column(String(32), ForeignKey("campaigns.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str] = _ws()
    phone: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200), default="")
    vars: Mapped[dict] = mapped_column(JSON, default=dict)
    # pending|calling|retry|completed|exhausted|failed|cancelled
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_call_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)  # call-now bumps this
    created_at: Mapped[datetime] = _created()


class ContactList(Base):
    __tablename__ = "contact_lists"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    name: Mapped[str] = mapped_column(String(200))
    contacts: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = _created()


class Lead(Base):
    __tablename__ = "leads"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    employee_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    phone: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(16), default="bulk")  # bulk|instant|inbound|manual|test
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    captured: Mapped[dict] = mapped_column(JSON, default=dict)
    fields: Mapped[dict] = mapped_column(JSON, default=dict)  # pre-call data from intake / CSV
    summary: Mapped[str] = mapped_column(Text, default="")
    sentiment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="new")  # new|contacted|qualified|won|lost
    priority: Mapped[str] = mapped_column(String(8), default="normal")  # hot|normal|low
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    callback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    time_to_call_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_call_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    marked_called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class LeadNote(Base):
    __tablename__ = "lead_notes"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    lead_id: Mapped[str] = mapped_column(String(32), ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created()


class Call(Base):
    __tablename__ = "calls"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    employee_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    contact_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lead_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    direction: Mapped[str] = mapped_column(String(8), default="outbound")
    source: Mapped[str] = mapped_column(String(16), default="bulk")  # bulk|instant|inbound|test|web|manual
    to_number: Mapped[str] = mapped_column(String(20), default="")
    from_number: Mapped[str] = mapped_column(String(20), default="")
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)  # queued|ringing|in_progress|completed|failed
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    duration_s: Mapped[int] = mapped_column(Integer, default=0)
    cost_paise: Mapped[int] = mapped_column(Integer, default=0)
    tier: Mapped[str] = mapped_column(String(16), default="standard")
    transcript: Mapped[list] = mapped_column(JSON, default=list)
    captured: Mapped[dict] = mapped_column(JSON, default=dict)
    pre_call: Mapped[dict] = mapped_column(JSON, default=dict)
    provider_trace: Mapped[list] = mapped_column(JSON, default=list)  # per turn: stage, provider, latency_ms, failed
    summary: Mapped[str] = mapped_column(Text, default="")
    sentiment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    ended_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
    provider: Mapped[str] = mapped_column(String(32), default="simulator")
    provider_call_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_web_call: Mapped[bool] = mapped_column(Boolean, default=False)
    callback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created()


class ProviderEvent(Base):
    """One row per telephony webhook event, unique on (provider, call_sid, event_type): duplicate or retried
    deliveries of the same event are recognised and never re-processed (so never billed twice)."""
    __tablename__ = "provider_events"
    __table_args__ = (UniqueConstraint("provider", "call_sid", "event_type", name="uq_provider_event"),)
    id: Mapped[str] = _id()
    provider: Mapped[str] = mapped_column(String(32))
    call_sid: Mapped[str] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(32))  # answered|terminal|ringing
    call_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="")
    duration_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = _created()


class ScheduledCall(Base):
    """One-off calls: instant lead intake, call-number, callbacks, test calls."""
    __tablename__ = "scheduled_calls"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    employee_id: Mapped[str] = mapped_column(String(32), ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    lead_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    campaign_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    phone: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200), default="")
    vars: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(16), default="instant")  # instant|callback|manual|test
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|calling|done|failed|cancelled
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    call_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = _created()


class PhoneNumber(Base):
    __tablename__ = "phone_numbers"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    number: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(String(120), default="")
    kind: Mapped[str] = mapped_column(String(16), default="business")  # business|shared
    monthly_fee: Mapped[int] = mapped_column(Integer, default=649)
    assigned_employee_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(16), default="active")
    bought_at: Mapped[datetime] = _created()
    renews_on: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChannelQuote(Base):
    __tablename__ = "channel_quotes"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    channel_count: Mapped[int] = mapped_column(Integer)
    unit_price_inr: Mapped[int] = mapped_column(Integer)
    total_inr: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="quoted")  # quoted|active|cancelled
    created_at: Mapped[datetime] = _created()


class Payment(Base):
    __tablename__ = "payments"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    order_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    amount_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="created")  # created|paid|failed
    provider_payment_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created()


class Transaction(Base):
    """Append-only credit ledger. amount_paise is signed: + top-up, - spend.
    (workspace_id, kind, ref_id) is unique so replaying a charge/top-up never moves money twice."""
    __tablename__ = "transactions"
    __table_args__ = (UniqueConstraint("workspace_id", "kind", "ref_id", name="uq_txn_idempotency"),)
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    kind: Mapped[str] = mapped_column(String(16))  # topup|call|number|channel|bonus|refund
    amount_paise: Mapped[int] = mapped_column(Integer)
    balance_after_paise: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(300), default="")
    ref_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    employee_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    minutes: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = _created()


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    name: Mapped[str] = mapped_column(String(120))
    key_prefix: Mapped[str] = mapped_column(String(24))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _created()


class InboundMessage(Base):
    """Messages callers leave with an inbound agent ("tell the owner...")."""
    __tablename__ = "inbound_messages"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    employee_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    call_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    from_number: Mapped[str] = mapped_column(String(20), default="")
    caller_name: Mapped[str] = mapped_column(String(200), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(8), default="open")  # open|done
    created_at: Mapped[datetime] = _created()


class PaymentEvent(Base):
    """Processed gateway webhook events, keyed by the gateway's event id (dedupe)."""
    __tablename__ = "payment_events"
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    kind: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = _created()
