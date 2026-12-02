import re
from datetime import date, datetime, timezone

from fastapi import HTTPException
from sqlalchemy import inspect

_PHONE_STRIP = re.compile(r"[\s\-().]")


def iso(v):
    if isinstance(v, datetime):
        if v.tzinfo is None:  # SQLite drops tzinfo; values are stored as UTC
            v = v.replace(tzinfo=timezone.utc)
        return v.isoformat().replace("+00:00", "Z")
    if isinstance(v, date):
        return v.isoformat()
    return v


def aware(v: datetime | None) -> datetime | None:
    return v.replace(tzinfo=timezone.utc) if v is not None and v.tzinfo is None else v


def row(obj, exclude: tuple = ()) -> dict:
    return {c.key: iso(getattr(obj, c.key)) for c in inspect(obj).mapper.column_attrs if c.key not in exclude}


def inr(paise: int | None) -> float:
    return round((paise or 0) / 100, 2)


def normalize_phone(raw) -> str:
    """Return E.164. 10-digit numbers are assumed Indian (+91)."""
    s = _PHONE_STRIP.sub("", str(raw or ""))
    if s.startswith("00"):
        s = "+" + s[2:]
    digits = s.lstrip("+")
    if not digits.isdigit():
        raise ValueError(f"invalid phone number: {raw!r}")
    if not s.startswith("+"):
        if len(digits) == 10:
            digits = "91" + digits
        elif len(digits) == 11 and digits.startswith("0"):
            digits = "91" + digits[1:]
    if not 8 <= len(digits) <= 15:
        raise ValueError(f"invalid phone number: {raw!r}")
    return "+" + digits


def phone_or_422(raw) -> str:
    try:
        return normalize_phone(raw)
    except ValueError as e:
        raise HTTPException(422, str(e))


def owned(db, model, obj_id: str, ws_id: str, ws_attr: str = "workspace_id"):
    obj = db.get(model, obj_id)
    if not obj or getattr(obj, ws_attr) != ws_id:
        raise HTTPException(404, f"{model.__name__} not found")
    return obj


def csv_list(v: str | None) -> list[str]:
    return [x for x in (v or "").split(",") if x]


def check_outbound_url(url: str) -> str:
    """Validate a user-supplied URL we will call server-side (webhooks, custom APIs): http(s) only and,
    unless ALLOW_PRIVATE_URLS=1, no loopback/private/link-local targets (SSRF guard)."""
    import ipaddress
    import os
    import socket
    from urllib.parse import urlparse

    u = urlparse(url or "")
    if u.scheme not in ("http", "https") or not u.hostname:
        raise HTTPException(422, "URL must be http(s) with a host")
    if os.environ.get("ALLOW_PRIVATE_URLS") == "1":
        return url
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise HTTPException(422, "URL host does not resolve")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise HTTPException(422, "URL points to a private network address")
    return url
