from app.clinical.risk import news2
from app.clinical.triage import triage


# ---------- pure logic
def test_news2_normal_is_low():
    s, risk, _ = news2(resp_rate=16, spo2=98, on_oxygen=False, systolic_bp=120, heart_rate=70,
                       alert=True, temperature_c=37.0)
    assert (s, risk) == (0, "low")


def test_news2_deteriorating_is_high():
    s, risk, _ = news2(resp_rate=26, spo2=90, on_oxygen=True, systolic_bp=85, heart_rate=135,
                       alert=False, temperature_c=39.5)
    assert s >= 7 and risk == "high"


def test_triage_chest_pain_is_level2_cardiology():
    t = triage(["Chest pain radiating to arm"], age=55)
    assert t["level"] == 2 and t["department"] == "Cardiology"


def test_triage_escalates_on_bad_vitals():
    vit = dict(heart_rate=140, systolic_bp=80, diastolic_bp=50, resp_rate=28, spo2=88,
               temperature_c=39.5, on_oxygen=True, alert=False)
    assert triage(["cough"], age=40, vitals=vit)["level"] == 1


# ---------- API flow
def test_auth_and_rbac(client, staff):
    assert client.get("/patients").status_code == 401
    # pharmacist may not register patients
    r = client.post("/patients", headers=staff["pharmacist"],
                    json={"full_name": "X", "date_of_birth": "1990-01-01", "gender": "F"})
    assert r.status_code == 403
    # non-admin cannot create users
    r = client.post("/auth/register", headers=staff["doctor"],
                    json={"email": "z@h.org", "full_name": "Z", "password": "Passw0rd!x", "role": "nurse"})
    assert r.status_code == 403
    assert client.get("/auth/me", headers=staff["nurse"]).json()["role"] == "nurse"


def test_full_hospital_flow(client, staff):
    # doctor + patient
    doc = client.post("/doctors", headers=staff["admin"],
                      json={"full_name": "Dr. Rao", "specialization": "Cardiology", "department": "Heart"}).json()
    pat = client.post("/patients", headers=staff["receptionist"],
                      json={"full_name": "Asha K", "date_of_birth": "1970-05-01", "gender": "F",
                            "allergies": "penicillin"})
    assert pat.status_code == 201
    pat = pat.json()
    assert pat["mrn"].startswith("MRN-")

    # appointments: booking + overlap detection
    slot = {"patient_id": pat["id"], "doctor_id": doc["id"], "scheduled_at": "2027-01-10T10:00:00",
            "duration_min": 30, "reason": "chest pain"}
    assert client.post("/appointments", headers=staff["receptionist"], json=slot).status_code == 201
    clash = {**slot, "scheduled_at": "2027-01-10T10:15:00"}
    assert client.post("/appointments", headers=staff["receptionist"], json=clash).status_code == 409
    free = client.get(f"/appointments/slots/{doc['id']}?day=2027-01-10", headers=staff["receptionist"]).json()
    assert "2027-01-10T10:00:00" not in free["free_slots"]
    assert "2027-01-10T09:00:00" in free["free_slots"]

    # vitals -> early warning -> watchlist
    bad = dict(heart_rate=135, systolic_bp=85, diastolic_bp=50, resp_rate=27, spo2=89,
               temperature_c=39.4, on_oxygen=True, alert=True)
    v = client.post(f"/patients/{pat['id']}/vitals", headers=staff["nurse"], json=bad).json()
    assert v["risk_level"] == "high"
    wl = client.get("/clinical/watchlist", headers=staff["doctor"]).json()
    assert any(w["patient_id"] == pat["id"] for w in wl)

    # pharmacy: allergy block, override, dispense, stock
    amox = client.post("/pharmacy/medicines", headers=staff["pharmacist"],
                       json={"name": "Penicillin V", "stock": 100, "unit_price": 2.5}).json()
    rx = {"patient_id": pat["id"], "doctor_id": doc["id"], "medicine_id": amox["id"],
          "dosage": "500mg tid", "quantity": 10}
    blocked = client.post("/pharmacy/prescriptions", headers=staff["doctor"], json=rx)
    assert blocked.status_code == 409 and "ALLERGY" in str(blocked.json())
    forced = client.post("/pharmacy/prescriptions?force=true", headers=staff["doctor"], json=rx)
    assert forced.status_code == 201 and forced.json()["warnings"]
    d = client.post(f"/pharmacy/prescriptions/{forced.json()['id']}/dispense", headers=staff["pharmacist"])
    assert d.status_code == 200 and d.json()["dispensed"] is True
    assert client.post(f"/pharmacy/prescriptions/{forced.json()['id']}/dispense",
                       headers=staff["pharmacist"]).status_code == 409
    meds = client.get("/pharmacy/medicines", headers=staff["pharmacist"]).json()
    assert [m for m in meds if m["id"] == amox["id"]][0]["stock"] == 90

    # lab
    order = client.post("/lab/orders", headers=staff["doctor"],
                        json={"patient_id": pat["id"], "doctor_id": doc["id"], "test_name": "Troponin"}).json()
    res = client.post(f"/lab/orders/{order['id']}/result", headers=staff["lab_tech"],
                      json={"result_value": 0.9, "unit": "ng/mL", "ref_low": 0.0, "ref_high": 0.04}).json()
    assert res["flag"] == "critical" and res["status"] == "completed"

    # billing
    inv = client.post("/billing/invoices", headers=staff["receptionist"],
                      json={"patient_id": pat["id"], "items": [
                          {"description": "Consultation", "quantity": 1, "unit_price": 500},
                          {"description": "Troponin", "quantity": 1, "unit_price": 350.5}]}).json()
    assert inv["total"] == 850.5 and inv["status"] == "unpaid"
    assert client.post(f"/billing/invoices/{inv['id']}/pay", headers=staff["receptionist"],
                       json={"amount": 850.5, "method": "card"}).json()["status"] == "paid"
    assert client.post(f"/billing/invoices/{inv['id']}/pay", headers=staff["receptionist"],
                       json={"amount": 1}).status_code == 409

    # summary + dashboard
    s = client.get(f"/patients/{pat['id']}/summary", headers=staff["doctor"]).json()
    assert "Asha K" in s["summary"] and "Troponin" in s["summary"]
    dash = client.get("/dashboard", headers=staff["admin"]).json()
    assert dash["patients"] >= 1 and dash["revenue_collected"] == 850.5
    assert client.get("/dashboard", headers=staff["doctor"]).status_code == 403


def test_validation(client, staff):
    r = client.post(f"/patients/1/vitals", headers=staff["nurse"],
                    json=dict(heart_rate=-5, systolic_bp=120, diastolic_bp=80, resp_rate=16, spo2=98,
                              temperature_c=37))
    assert r.status_code == 422
    assert client.post("/auth/login", data={"username": "admin@h.org", "password": "wrong"}).status_code == 401


# ---------- new real-world features
def _mk(client, staff):
    doc = client.post("/doctors", headers=staff["admin"],
                      json={"full_name": "Dr. Z", "specialization": "General Medicine", "department": "General Medicine"}).json()
    pat = client.post("/patients", headers=staff["receptionist"],
                      json={"full_name": "Walk In", "date_of_birth": "1990-01-01", "gender": "M"}).json()
    return doc, pat


def test_queue_priority_and_tokens(client, staff):
    doc, p1 = _mk(client, staff)
    p2 = client.post("/patients", headers=staff["receptionist"],
                     json={"full_name": "Second", "date_of_birth": "1985-01-01", "gender": "F"}).json()
    a = client.post("/queue", headers=staff["receptionist"],
                    json={"patient_id": p1["id"], "department": "General Medicine", "complaint": "mild cough"})
    b = client.post("/queue", headers=staff["receptionist"],
                    json={"patient_id": p2["id"], "department": "General Medicine", "complaint": "chest pain"})
    assert a.status_code == 201 and b.status_code == 201
    assert b.json()["priority"] < a.json()["priority"]          # chest pain outranks cough
    assert a.json()["token"].startswith("G-")
    order = client.get("/queue?department=General Medicine", headers=staff["nurse"]).json()
    assert order[0]["patient_id"] == p2["id"]                  # urgent first despite arriving later
    dup = client.post("/queue", headers=staff["receptionist"],
                      json={"patient_id": p1["id"], "department": "General Medicine"})
    assert dup.status_code == 409
    r = client.patch(f"/queue/{b.json()['id']}/status", headers=staff["doctor"], json={"status": "in_consultation"})
    assert r.json()["status"] == "in_consultation"
    notes = client.get("/notifications?unread=true", headers=staff["doctor"]).json()
    assert any("Urgent walk-in" in n["title"] for n in notes)


def test_admission_discharge_and_beds(client, staff):
    doc, pat = _mk(client, staff)
    ward = client.post("/wards", headers=staff["admin"], json={"name": "Ward T", "kind": "general"}).json()
    bed = client.post(f"/wards/{ward['id']}/beds", headers=staff["admin"], json={"label": "T-01"}).json()
    adm = client.post("/admissions", headers=staff["doctor"], json={
        "patient_id": pat["id"], "doctor_id": doc["id"], "bed_id": bed["id"], "diagnosis": "Pneumonia"})
    assert adm.status_code == 201
    # bed now taken, patient cannot be admitted twice
    assert client.post("/admissions", headers=staff["doctor"], json={
        "patient_id": pat["id"], "doctor_id": doc["id"], "bed_id": bed["id"]}).status_code == 409
    ov = client.get("/wards", headers=staff["nurse"]).json()
    beds = [b for w in ov if w["id"] == ward["id"] for b in w["beds"]]
    assert beds[0]["status"] == "occupied" and beds[0]["patient_name"] == "Walk In"
    assert client.patch(f"/beds/{bed['id']}/status", headers=staff["nurse"],
                        json={"status": "available"}).status_code == 409
    d = client.post(f"/admissions/{adm.json()['id']}/discharge", headers=staff["doctor"],
                    json={"notes": "Recovered", "follow_up_days": 10})
    assert d.status_code == 200 and "DISCHARGE SUMMARY" in d.json()["discharge_summary"]
    assert "Pneumonia" in d.json()["discharge_summary"] and "10 days" in d.json()["discharge_summary"]
    ov = client.get("/wards", headers=staff["nurse"]).json()
    assert [b for w in ov if w["id"] == ward["id"] for b in w["beds"]][0]["status"] == "cleaning"
    assert client.patch(f"/beds/{bed['id']}/status", headers=staff["nurse"],
                        json={"status": "available"}).status_code == 200
    tl = client.get(f"/patients/{pat['id']}/timeline", headers=staff["doctor"]).json()
    assert {e["title"] for e in tl} >= {"Admitted", "Discharged"}


def test_billing_discount_tax_partial_and_insurance(client, staff):
    doc, pat = _mk(client, staff)
    inv = client.post("/billing/invoices", headers=staff["receptionist"], json={
        "patient_id": pat["id"], "discount_pct": 10, "tax_pct": 5,
        "items": [{"description": "Surgery", "quantity": 1, "unit_price": 1000}]}).json()
    assert inv["total"] == 945.0                                  # 1000 * 0.9 * 1.05
    claim = client.post(f"/billing/invoices/{inv['id']}/claim", headers=staff["receptionist"],
                        json={"provider": "StarCare", "amount": 600}).json()
    assert claim["claim_status"] == "submitted" and claim["balance_due"] == 945.0   # not covered until approved
    ok = client.post(f"/billing/invoices/{inv['id']}/claim/decision", headers=staff["receptionist"],
                     json={"approved": True}).json()
    assert ok["balance_due"] == 345.0 and ok["status"] == "partial"
    assert client.post(f"/billing/invoices/{inv['id']}/pay", headers=staff["receptionist"],
                       json={"amount": 400}).status_code == 422   # more than the balance
    part = client.post(f"/billing/invoices/{inv['id']}/pay", headers=staff["receptionist"],
                       json={"amount": 100, "method": "upi"}).json()
    assert part["balance_due"] == 245.0 and part["status"] == "partial"
    done = client.post(f"/billing/invoices/{inv['id']}/pay", headers=staff["receptionist"],
                       json={"amount": 245}).json()
    assert done["status"] == "paid" and done["balance_due"] == 0
    csv = client.get("/billing/export.csv", headers=staff["receptionist"])
    assert csv.status_code == 200 and "invoice_id" in csv.text and csv.headers["content-type"].startswith("text/csv")


def test_expired_medicine_blocked_and_alerts(client, staff):
    doc, pat = _mk(client, staff)
    med = client.post("/pharmacy/medicines", headers=staff["pharmacist"], json={
        "name": "Old Syrup", "stock": 5, "unit_price": 3, "reorder_level": 10, "expiry_date": "2020-01-01"}).json()
    rx = client.post("/pharmacy/prescriptions", headers=staff["doctor"], json={
        "patient_id": pat["id"], "doctor_id": doc["id"], "medicine_id": med["id"], "dosage": "5ml", "quantity": 1}).json()
    r = client.post(f"/pharmacy/prescriptions/{rx['id']}/dispense", headers=staff["pharmacist"])
    assert r.status_code == 409 and "expired" in r.json()["detail"]
    assert any(m["id"] == med["id"] for m in client.get("/pharmacy/expiring", headers=staff["pharmacist"]).json())
    fresh = client.post(f"/pharmacy/medicines/{med['id']}/restock", headers=staff["pharmacist"],
                        json={"quantity": 50, "batch_no": "NEW1", "expiry_date": "2099-01-01"}).json()
    assert fresh["stock"] == 55
    assert client.post(f"/pharmacy/prescriptions/{rx['id']}/dispense", headers=staff["pharmacist"]).status_code == 200


def test_login_lockout_and_admin_controls(client, staff):
    r = client.post("/auth/register", headers=staff["admin"], json={
        "email": "lock@h.org", "full_name": "Lock Me", "password": "Passw0rd!x", "role": "nurse"})
    uid = r.json()["id"]
    for _ in range(5):
        assert client.post("/auth/login", data={"username": "lock@h.org", "password": "nope"}).status_code == 401
    locked = client.post("/auth/login", data={"username": "lock@h.org", "password": "Passw0rd!x"})
    assert locked.status_code == 423
    assert client.patch(f"/admin/users/{uid}", headers=staff["admin"], json={"unlock": True}).status_code == 200
    assert client.post("/auth/login", data={"username": "lock@h.org", "password": "Passw0rd!x"}).status_code == 200
    assert client.patch(f"/admin/users/{uid}", headers=staff["admin"], json={"is_active": False}).json()["is_active"] is False
    assert client.post("/auth/login", data={"username": "lock@h.org", "password": "Passw0rd!x"}).status_code == 401
    assert client.get("/admin/audit?action=login", headers=staff["admin"]).status_code == 200
    assert client.get("/admin/users", headers=staff["nurse"]).status_code == 403
    assert client.get("/auth/setup-status").json() == {"needs_setup": False}
    ov = client.get("/analytics/overview?days=7", headers=staff["admin"]).json()
    assert len(ov["labels"]) == 7 == len(ov["revenue"])


def test_frontend_is_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "MediSync" in r.text
    assert client.get("/app.js").status_code == 200


def test_events_hub_delivers_after_commit_and_filters_by_role():
    import asyncio

    from app.database import SessionLocal
    from app.events import emit, hub

    async def scenario():
        loop = asyncio.get_running_loop()
        nurse, doctor = hub.subscribe("nurse", loop), hub.subscribe("doctor", loop)
        with SessionLocal() as db:
            emit(db, "queue", "Token X-001 joined")                       # everyone
            emit(db, "notification", "Critical lab", role="doctor")        # doctors only
            assert nurse.queue.empty()                                     # nothing before commit
            db.commit()
        await asyncio.sleep(0.05)
        got = lambda s: [s.queue.get_nowait()["topic"] for _ in range(s.queue.qsize())]
        out = got(nurse), got(doctor)
        with SessionLocal() as db:
            emit(db, "queue", "rolled back")
            db.rollback()
        await asyncio.sleep(0.05)
        out += (nurse.queue.qsize(),)
        hub.unsubscribe(nurse); hub.unsubscribe(doctor)
        return out

    n, d, after_rollback = asyncio.run(scenario())
    assert n == ["queue"] and d == ["queue", "notification"] and after_rollback == 0


def test_event_stream_requires_token(client):
    assert client.get("/events").status_code == 401
    assert client.get("/events", headers={"Authorization": "Bearer nope"}).status_code == 401


# ---------- reporting lines, team calls, workforce
def _mkuser(client, staff, email, role, position=None, department=None, manager_id=None):
    r = client.post("/auth/register", headers=staff["admin"], json={
        "email": email, "full_name": email.split("@")[0].title(), "password": "Passw0rd!x", "role": role,
        "position": position, "department": department, "manager_id": manager_id})
    assert r.status_code == 201, r.text
    h = _login_h(client, email)
    return r.json(), h


def _login_h(client, email):
    r = client.post("/auth/login", data={"username": email, "password": "Passw0rd!x"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_doctor_calls_only_workers_below(client, staff):
    ceo, ceo_h = _mkuser(client, staff, "boss@h.org", "ceo", "Chief Executive Officer", "Administration")
    doc, doc_h = _mkuser(client, staff, "drcall@h.org", "doctor", "Consultant Physician", "Medicine", ceo["id"])
    nurse, nurse_h = _mkuser(client, staff, "nursecall@h.org", "nurse", "Staff Nurse", "Nursing", doc["id"])
    other, other_h = _mkuser(client, staff, "othernurse@h.org", "nurse", "Staff Nurse", "Nursing")  # reports to nobody
    assert [m["id"] for m in client.get("/staff/team", headers=doc_h).json()] == [nurse["id"]]
    assert client.get("/staff/team", headers=nurse_h).json() == []

    ok = client.post("/staff/calls", headers=doc_h, json={"to_user_id": nurse["id"], "message": "Bed 4 needs you", "urgency": "urgent", "location": "ICU"})
    assert ok.status_code == 201 and ok.json()["status"] == "sent" and ok.json()["to_name"] == "Nursecall"
    # not below the doctor, and a nurse cannot call upwards
    assert client.post("/staff/calls", headers=doc_h, json={"to_user_id": other["id"], "message": "Come here"}).status_code == 403
    assert client.post("/staff/calls", headers=nurse_h, json={"to_user_id": doc["id"], "message": "Come here"}).status_code == 403
    # the recipient sees it, privately, and acknowledges it
    inbox = client.get("/staff/calls?box=inbox", headers=nurse_h).json()
    assert len(inbox) == 1 and inbox[0]["message"] == "Bed 4 needs you"
    assert client.get("/staff/calls?box=inbox", headers=other_h).json() == []
    assert any("calling you" in n["title"] for n in client.get("/notifications", headers=nurse_h).json())
    assert not any("calling you" in n["title"] for n in client.get("/notifications", headers=other_h).json())
    assert client.post(f"/staff/calls/{inbox[0]['id']}/acknowledge", headers=other_h).status_code == 404
    assert client.post(f"/staff/calls/{inbox[0]['id']}/acknowledge", headers=nurse_h).json()["status"] == "acknowledged"
    assert client.post(f"/staff/calls/{inbox[0]['id']}/acknowledge", headers=nurse_h).status_code == 409
    assert client.post(f"/staff/calls/{inbox[0]['id']}/complete", headers=doc_h).json()["status"] == "completed"
    # off duty blocks routine calls but not emergencies
    assert client.post("/staff/me/duty", headers=nurse_h, json={"on_duty": False}).json()["on_duty"] is False
    assert client.post("/staff/calls", headers=doc_h, json={"to_user_id": nurse["id"], "message": "Quick one"}).status_code == 409
    assert client.post("/staff/calls", headers=doc_h, json={"to_user_id": nurse["id"], "message": "Code blue", "urgency": "emergency"}).status_code == 201
    # the CEO may call anyone
    assert client.post("/staff/calls", headers=ceo_h, json={"to_user_id": doc["id"], "message": "Board in 10"}).status_code == 201


def test_ceo_workforce_against_position_requirements(client, staff):
    _mkuser(client, staff, "ceo2@h.org", "ceo", "Chief Executive Officer", "Administration")
    ceo_h = _login_h(client, "ceo2@h.org")
    for i in range(2):
        _mkuser(client, staff, f"pharm{i}@h.org", "pharmacist", "Pharmacist", "Pharmacy")
    req = client.post("/staff/requirements", headers=ceo_h, json={"position": "Pharmacist", "department": "Pharmacy",
                      "required_count": 3, "qualification": "B.Pharm"})
    assert req.status_code == 201 and req.json()["filled"] == 2 and req.json()["gap"] == 1 and req.json()["status"] == "understaffed"
    assert client.post("/staff/requirements", headers=ceo_h, json={"position": "pharmacist", "department": "PHARMACY",
                       "required_count": 1}).status_code == 409
    who = client.get("/staff?position=Pharmacist&department=Pharmacy", headers=ceo_h).json()
    assert len(who) == 2 and all(w["position"] == "Pharmacist" for w in who)
    assert client.get("/staff?q=pharm1", headers=ceo_h).json()[0]["email"] == "pharm1@h.org"
    fixed = client.patch(f"/staff/requirements/{req.json()['id']}", headers=ceo_h, json={"required_count": 2}).json()
    assert fixed["status"] == "fully staffed" and fixed["gap"] == 0
    s = client.get("/staff/summary", headers=ceo_h).json()
    assert s["workers"] >= 3 and "open_positions" in s
    # the CEO sees the dashboard; other roles do not see workforce data
    assert client.get("/dashboard", headers=ceo_h).status_code == 200
    assert client.get("/staff", headers=staff["doctor"]).status_code == 403
    assert client.get("/staff/requirements", headers=staff["nurse"]).status_code == 403
    assert client.delete(f"/staff/requirements/{req.json()['id']}", headers=ceo_h).status_code == 204


def test_reporting_line_cannot_loop(client, staff):
    a, _ = _mkuser(client, staff, "lead@h.org", "doctor", "Consultant Physician", "Medicine")
    b, _ = _mkuser(client, staff, "junior@h.org", "nurse", "Staff Nurse", "Nursing", a["id"])
    r = client.patch(f"/admin/users/{a['id']}", headers=staff["admin"], json={"manager_id": b["id"]})
    assert r.status_code == 409 and "loop" in r.json()["detail"]
    assert client.patch(f"/admin/users/{b['id']}", headers=staff["admin"], json={"position": "Senior Nurse"}).json()["position"] == "Senior Nurse"
    assert client.patch(f"/admin/users/{b['id']}", headers=staff["admin"], json={"clear_manager": True}).json()["manager_id"] is None


# ---------- emergency alerts
def test_emergency_alert_flow(client, staff):
    ceo, ceo_h = _mkuser(client, staff, "ceo3@h.org", "ceo", "Chief Executive Officer", "Administration")
    doc, doc_h = _mkuser(client, staff, "emdoc@h.org", "doctor", "Consultant Physician", "Medicine", ceo["id"])
    n1, n1_h = _mkuser(client, staff, "emn1@h.org", "nurse", "Staff Nurse", "Nursing", doc["id"])
    n2, n2_h = _mkuser(client, staff, "emn2@h.org", "nurse", "Staff Nurse", "Nursing")          # not on the doctor's team
    off, off_h = _mkuser(client, staff, "emoff@h.org", "nurse", "Staff Nurse", "Nursing")
    phar, phar_h = _mkuser(client, staff, "emph@h.org", "pharmacist", "Pharmacist", "Pharmacy")
    client.post("/staff/me/duty", headers=off_h, json={"on_duty": False})
    pat = client.post("/patients", headers=staff["receptionist"], json={"full_name": "Case Patient", "date_of_birth": "1960-02-02", "gender": "M"}).json()
    ward = client.post("/wards", headers=staff["admin"], json={"name": "Ward E", "kind": "icu"}).json()
    bed = client.post(f"/wards/{ward['id']}/beds", headers=staff["admin"], json={"label": "E-09"}).json()
    dd = client.post("/doctors", headers=staff["admin"], json={"full_name": "Dr E", "specialization": "ICU", "department": "ICU"}).json()
    client.post("/admissions", headers=staff["doctor"], json={"patient_id": pat["id"], "doctor_id": dd["id"], "bed_id": bed["id"]})

    body = {"code_type": "code_blue", "patient_id": pat["id"], "audience": "clinical", "details": "No pulse", "confirm": True}
    assert client.post("/emergency/alerts", headers=doc_h, json={**body, "confirm": False}).status_code == 422
    assert client.post("/emergency/alerts", headers=phar_h, json=body).status_code == 403          # pharmacists cannot raise codes
    r = client.post("/emergency/alerts", headers=doc_h, json=body)
    assert r.status_code == 201 and r.json()["location"] == "Ward E, bed E-09"                      # location came from the bed
    aid = r.json()["id"]
    # on-duty clinical staff and leadership are alerted; off-duty nurse and pharmacist are not; the raiser is not
    mine = lambda h: client.get("/emergency/alerts", headers=h).json()[0]
    assert mine(n1_h)["my_status"] == "notified" and mine(n2_h)["my_status"] == "notified" and mine(ceo_h)["my_status"] == "notified"
    assert mine(off_h)["my_status"] is None and mine(phar_h)["my_status"] is None and mine(doc_h)["my_status"] is None
    # patient identity is only shown to people involved
    assert mine(n1_h)["patient_name"] == "Case Patient" and mine(phar_h)["patient_name"] is None
    # private alert in the recipient's own notifications
    assert any(n["title"].startswith("CODE BLUE") for n in client.get("/notifications", headers=n1_h).json())
    assert not any(n["title"].startswith("CODE BLUE") for n in client.get("/notifications", headers=phar_h).json())
    # responding
    assert client.post(f"/emergency/alerts/{aid}/respond", headers=phar_h, json={"status": "responding"}).status_code == 403
    done = client.post(f"/emergency/alerts/{aid}/respond", headers=n1_h, json={"status": "responding", "eta_min": 2}).json()
    assert done["responding"] == 1 and done["first_response_sec"] is not None and done["my_status"] == "responding"
    assert client.post(f"/emergency/alerts/{aid}/respond", headers=n1_h, json={"status": "on_scene"}).json()["on_scene"] == 1
    assert mine(doc_h)["responders"][0]["name"] == "Emn1"
    # resolving
    assert client.post(f"/emergency/alerts/{aid}/resolve", headers=n2_h, json={}).status_code == 403
    assert client.post(f"/emergency/alerts/{aid}/resolve", headers=doc_h, json={"outcome": "ROSC achieved"}).json()["status"] == "resolved"
    assert client.get("/emergency/alerts", headers=doc_h).json() == []
    assert client.get("/emergency/alerts?status=resolved", headers=doc_h).json()[0]["outcome"] == "ROSC achieved"
    assert client.post(f"/emergency/alerts/{aid}/respond", headers=n2_h, json={"status": "responding"}).status_code == 409
    # team audience reaches only the doctor's reports, even off duty
    client.post("/staff/me/duty", headers=n1_h, json={"on_duty": False})
    t = client.post("/emergency/alerts", headers=doc_h, json={"code_type": "rapid_response", "location": "Bay 2", "audience": "team", "confirm": True}).json()
    assert t["notified"] >= 3 and mine(n1_h)["my_status"] == "notified" and mine(n2_h)["my_status"] is None   # n1 plus every admin and CEO account
    assert client.post("/emergency/alerts", headers=doc_h, json={"code_type": "fire", "audience": "team", "confirm": True}).status_code == 422  # needs a location
