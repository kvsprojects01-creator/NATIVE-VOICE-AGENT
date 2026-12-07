"""VaaniDesk API: FastAPI app, routers under /v1, consistent error envelope, background call runner."""
import asyncio
import contextlib
import logging
import re
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import config, runner
from .db import create_schema
from .events import hub
from .routers import auth, billing, calls, campaigns, employees, leads, misc, numbers, telephony

log = logging.getLogger("app")
CODES = {400: "bad_request", 401: "unauthorized", 402: "insufficient_credits", 403: "forbidden", 404: "not_found",
         405: "method_not_allowed", 409: "conflict", 413: "payload_too_large", 422: "validation_error",
         429: "rate_limited", 503: "unavailable"}
_RID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_TOKEN_QS = re.compile(r"(token=)[^&\s\"]+")


class _RedactTokens(logging.Filter):
    """The WebSocket authenticates with ?token=…; keep JWTs/API keys out of server logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "token=" in msg:
            record.msg, record.args = _TOKEN_QS.sub(r"\1[redacted]", msg), ()
        return True


for _name in ("uvicorn.access", "uvicorn.error"):
    logging.getLogger(_name).addFilter(_RedactTokens())


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    create_schema()
    hub.loop = asyncio.get_running_loop()
    if config.REDIS_URL:  # several workers: fan realtime events out through Redis
        import redis
        hub.start_bus(redis.Redis.from_url(config.REDIS_URL, socket_connect_timeout=2, health_check_interval=30))
    task = asyncio.create_task(runner.run_forever()) if config.RUNNER_ENABLED else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if hub.bus is not None:
            hub.stop_bus()
        hub.loop = None


app = FastAPI(title="VaaniDesk API", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Request-ID"])


@app.middleware("http")
async def request_id(request: Request, call_next):
    rid = request.headers.get("x-request-id", "")
    request.state.request_id = rid if _RID.match(rid) else uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


def _error(request: Request, status: int, message: str, code: str | None = None, **extra) -> JSONResponse:
    rid = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    body = {"error": {"code": code or CODES.get(status, "error"), "message": message, "request_id": rid, **extra}}
    return JSONResponse(body, status, headers={"X-Request-ID": rid})


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    msg = exc.detail if isinstance(exc.detail, str) else "Request failed"
    resp = _error(request, exc.status_code, msg)
    for k, v in (exc.headers or {}).items():
        resp.headers[k] = v
    return resp


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errs = [{"loc": list(e.get("loc", ())), "msg": e.get("msg", "")} for e in exc.errors()]
    first = errs[0] if errs else {"loc": [], "msg": "invalid request"}
    field = ".".join(str(p) for p in first["loc"] if p not in ("body", "query", "path"))
    return _error(request, 422, f"{field}: {first['msg']}" if field else first["msg"], details=errs)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return _error(request, 500, "Internal server error", "internal_error")


for r in (auth.router, employees.router, campaigns.router, calls.router, leads.router, numbers.router,
          billing.router, misc.router, telephony.router, misc.public):
    app.include_router(r, prefix="/v1")
app.include_router(misc.public)  # documented public intake URL: /lead-intake/{slug}


@app.get("/health")
def health():
    return {"ok": True}
