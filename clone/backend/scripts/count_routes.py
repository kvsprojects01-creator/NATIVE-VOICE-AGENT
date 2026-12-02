import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app.main import app
from fastapi.routing import APIRoute, APIWebSocketRoute

def flat(routes, prefix=""):
    for r in routes:
        if hasattr(r, "original_router"):
            p = prefix + (r.include_context.prefix if hasattr(r, "include_context") and hasattr(r.include_context, "prefix") else "")
            yield from flat(r.original_router.routes, p)
        else:
            yield prefix, r

items = list(flat(app.routes))
api = [(p, r) for p, r in items if isinstance(r, APIRoute)]
wsr = [(p, r) for p, r in items if isinstance(r, APIWebSocketRoute)]
ops = sum(len(r.methods) for _, r in api)
print(f"total route objects={len(items)} http_routes={len(api)} http_method_ops={ops} websocket={len(wsr)}")
for p, r in wsr: print("WS", p + r.path)
