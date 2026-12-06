"""{{placeholders}} in the welcome message and script are filled from the contact, never spoken literally."""
import asyncio

from app.providers.voice_ai import VoiceEngine


class RecordingLLM:
    """Stands in for the LLM chain: echoes the scripted hint and records the system prompt it was given."""
    stage = "llm"

    def __init__(self):
        self.systems = []

    def call(self, method, system, messages, language, hint=None):
        self.systems.append(system)
        return hint or "ok", {"stage": "llm", "provider": "fake", "latency_ms": 0}


EMP = {
    "name": "Priya", "language": "English", "tier": "standard", "voice": None, "variables": [],
    "welcome_message": "Hello {{name}}, this is {{agent}} from {{ biz }} about your flat in {{city}}.{{missing}}",
    "script": "Confirm they still live in {{city}} and want a flat.\nAsk {{ name }} about the budget for {{unknown_key}} homes.",
}


def _converse(contact, emp=EMP, llm=None):
    return VoiceEngine(llm=llm).converse(employee=emp, contact=contact, seed="seed-1", business_name="Acme Homes")


def test_welcome_message_placeholders_are_filled_from_contact():
    conv = _converse({"name": "Ravi Kumar", "phone": "+919876543210", "city": "Pune"})
    assert conv.transcript[0]["content"] == "Hello Ravi Kumar, this is Priya from Acme Homes about your flat in Pune."


def test_script_lines_and_llm_system_prompt_are_rendered():
    llm = RecordingLLM()
    conv = _converse({"name": "Ravi", "city": "Pune"}, llm=llm)
    spoken = [t["content"] for t in conv.transcript if t["role"] == "assistant"]
    assert "Confirm they still live in Pune and want a flat" in spoken
    assert "Ask Ravi about the budget for  homes" in spoken
    assert llm.systems and all("{{" not in s and "Pune" in s for s in llm.systems)


def test_unknown_or_hostile_placeholders_render_empty_and_never_crash():
    emp = {**EMP, "welcome_message": "Hi {{name.__class__}}{{ __import__ }}{{0}}{{}}{{ name }}!", "script": ""}
    conv = _converse({"name": None, "phone": None}, emp=emp)
    assert conv.transcript[0]["content"] == "Hi {{}}!"  # {{}} is not a placeholder: left as typed
    assert all("{{name" not in t["content"] for t in conv.transcript)


def test_no_placeholder_anywhere_in_transcript():
    conv = _converse({"name": "Ravi"})
    assert all("{{" not in t["content"] and "}}" not in t["content"] for t in conv.transcript)


def test_run_call_passes_contact_csv_columns_to_the_voice_engine(client, auth, employee, monkeypatch):
    from app import services
    from app.db import SessionLocal
    from app.models import Employee, Workspace

    seen = {}

    class Spy(VoiceEngine):
        def converse(self, *, employee, contact, seed, business_name=""):
            seen.update(contact)
            return super().converse(employee=employee, contact=contact, seed=seed, business_name=business_name)

    monkeypatch.setattr(services, "get_voice_ai", lambda: Spy())
    monkeypatch.setattr(services, "_schedule_deliveries", lambda call_id: None)
    with SessionLocal() as db:
        emp = db.get(Employee, employee["id"])
        emp.welcome_message = "Hi {{name}} from {{city}}"
        db.commit()
        ws = db.get(Workspace, emp.workspace_id)
        call = services.create_call(db, ws_id=ws.id, emp=emp, to="web", source="web", name="Ravi",
                                    pre_call={"city": "Pune", "plan": "2BHK"}, is_web_call=True)
        call_id = call.id
    asyncio.run(services._run_call(call_id, "Acme"))
    assert seen["name"] == "Ravi" and seen["city"] == "Pune" and seen["plan"] == "2BHK"
    r = auth and client.get(f"/v1/calls/{call_id}", headers=auth)
    assert r.status_code == 200, r.text
    assert r.json()["transcript"][0]["content"] == "Hi Ravi from Pune"
