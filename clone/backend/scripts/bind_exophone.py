"""Operator tool: bind an ExoPhone (a real Exotel number) to a workspace and, optionally, an employee, so inbound
calls to it route to that employee and outbound calls from that employee use it as caller ID.

Deliberately not an API route: all workspaces share the platform's Exotel account, so letting tenants claim
numbers themselves would let one tenant take another's. Run it with the same env as the API:

  TELEPHONY_PROVIDER=exotel EXOTEL_SID=... EXOTEL_API_KEY=... EXOTEL_API_TOKEN=... EXOTEL_SUBDOMAIN=... \\
    .venv/bin/python scripts/bind_exophone.py --workspace <workspace_id> --number 08047112233 [--employee <id>]

The number is checked against the account's ExoPhones (GET /v2_beta/Accounts/{sid}/IncomingPhoneNumbers) unless
--no-verify is given. No credits are charged: Exotel bills the number to the platform account.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Employee, PhoneNumber, Workspace  # noqa: E402
from app.util import normalize_phone  # noqa: E402


def bind(workspace_id: str, number: str, employee_id: str | None = None, verify: bool = True, label: str = "") -> dict:
    e164 = normalize_phone(number)
    if verify:
        from app.providers.exotel import ExotelTelephony
        owned = {normalize_phone(n) for n in ExotelTelephony().list_exophones()}
        if e164 not in owned:
            raise SystemExit(f"{e164} is not an ExoPhone on this Exotel account")
    with SessionLocal() as db:
        if not db.get(Workspace, workspace_id):
            raise SystemExit(f"unknown workspace {workspace_id}")
        taken = db.query(PhoneNumber).filter(PhoneNumber.number == e164, PhoneNumber.status != "released").first()
        if taken and taken.workspace_id != workspace_id:
            raise SystemExit(f"{e164} is already bound to another workspace")
        n = taken or PhoneNumber(workspace_id=workspace_id, number=e164, kind="exophone", monthly_fee=0,
                                 label=label or "ExoPhone", auto_renew=False)
        db.add(n)
        db.flush()
        if employee_id:
            emp = db.get(Employee, employee_id)
            if not emp or emp.workspace_id != workspace_id:
                raise SystemExit(f"unknown employee {employee_id} in that workspace")
            if n.assigned_employee_id and n.assigned_employee_id != emp.id:
                old = db.get(Employee, n.assigned_employee_id)
                if old and old.number_id == n.id:
                    old.number_id = None
            n.assigned_employee_id, emp.number_id = emp.id, n.id
        db.commit()
        return {"id": n.id, "number": n.number, "employee_id": n.assigned_employee_id}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--number", required=True)
    ap.add_argument("--employee")
    ap.add_argument("--label", default="")
    ap.add_argument("--no-verify", action="store_true")
    a = ap.parse_args()
    Base.metadata.create_all(engine)
    print(bind(a.workspace, a.number, a.employee, verify=not a.no_verify, label=a.label))
