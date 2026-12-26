"""Demo traffic generator. Makes the app look like a busy hospital.

Enable with DEMO_SIMULATION=1. It writes fake walk-ins, vitals, lab results and bed
movements into the *same database*, so use it only on a demo database.
"""
import asyncio
import logging
import random
import uuid
from datetime import date, timedelta

from sqlalchemy import select

from . import models
from .clinical.risk import news2
from .clinical.triage import triage
from .database import SessionLocal
from .events import emit
from .models import utcnow
from .notify import notify
from .routers.lab import flag_result
from .routers.patients import age_of
from .routers.wards import build_discharge_summary

log = logging.getLogger("medisync.simulate")
COMPLAINTS = [("chest pain", "Cardiology"), ("fever for two days", "General Medicine"), ("knee pain after a fall", "Orthopedics"),
              ("severe headache", "Neurology"), ("persistent cough", "General Medicine"), ("sprained ankle", "Orthopedics"),
              ("difficulty breathing", "Emergency"), ("abdominal pain", "General Medicine"), ("rash and itching", "General Medicine"),
              ("high fever and vomiting", "General Medicine"), ("slurred speech", "Neurology"), ("back pain", "Orthopedics")]
NAMES = ["Anita Desai", "Vikram Singh", "Pooja Nair", "Imran Qureshi", "Divya Menon", "Sanjay Gupta", "Kavya Reddy",
         "Mohan Das", "Ritu Sharma", "Arun Kumar", "Sneha Patil", "Faisal Khan", "Geeta Rao", "Harish Babu", "Leela Joseph"]
TESTS = [("Complete blood count", "g/dL", 12, 16, 8, 18), ("Blood glucose (fasting)", "mg/dL", 70, 100, 60, 190),
         ("Troponin I", "ng/mL", 0, 0.04, 0.0, 0.6), ("Serum creatinine", "mg/dL", 0.6, 1.2, 0.5, 3.0), ("CRP", "mg/L", 0, 5, 0, 80)]


def _today():
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)


def _new_patient(db):
    p = models.Patient(mrn="MRN-" + uuid.uuid4().hex[:8].upper(), full_name=random.choice(NAMES),
                       date_of_birth=date.today() - timedelta(days=random.randint(365 * 4, 365 * 85)),
                       gender=random.choice(["Female", "Male"]), phone=f"98765{random.randint(10000, 99999)}",
                       blood_group=random.choice(["A+", "B+", "O+", "AB+", "O-"]))
    db.add(p); db.flush()
    return p


def _join_queue(db):
    active = {e.patient_id for e in db.scalars(select(models.QueueEntry).where(
        models.QueueEntry.status.in_(["waiting", "in_consultation"])))}
    pool = [p for p in db.scalars(select(models.Patient)) if p.id not in active]
    p = _new_patient(db) if (not pool or random.random() < 0.4) else random.choice(pool)
    complaint, dept = random.choice(COMPLAINTS)
    pri = triage([complaint], age_of(p))["level"]
    n = len(db.scalars(select(models.QueueEntry.id).where(models.QueueEntry.department == dept,
                                                           models.QueueEntry.created_at >= _today())).all())
    e = models.QueueEntry(patient_id=p.id, department=dept, priority=pri, complaint=complaint, token=f"{dept[:1]}-{n + 1:03d}")
    db.add(e)
    if pri <= 2:
        notify(db, "doctor", "critical" if pri == 1 else "warning", f"Urgent walk-in (level {pri}): {p.full_name}", complaint, "#/queue")
    emit(db, "queue", f"Token {e.token} joined the {dept} queue (priority {pri})")


def _call_next(db):
    waiting = db.scalars(select(models.QueueEntry).where(models.QueueEntry.status == "waiting",
                                                         models.QueueEntry.created_at >= _today())).all()
    if not waiting:
        return _join_queue(db)
    e = sorted(waiting, key=lambda e: (e.priority, e.created_at))[0]
    e.status, e.called_at = "in_consultation", utcnow()
    emit(db, "queue", f"Token {e.token}: in consultation")


def _finish(db):
    cur = db.scalars(select(models.QueueEntry).where(models.QueueEntry.status == "in_consultation")).all()
    if not cur:
        return _call_next(db)
    e = random.choice(cur)
    e.status = "done"
    emit(db, "queue", f"Token {e.token}: done")


def _vitals(db):
    ps = db.scalars(select(models.Patient)).all()
    if not ps:
        return
    p, sick = random.choice(ps), random.random() < 0.25
    v = dict(heart_rate=random.randint(112, 140) if sick else random.randint(60, 95),
             systolic_bp=random.randint(80, 98) if sick else random.randint(105, 135),
             diastolic_bp=random.randint(50, 62) if sick else random.randint(65, 85),
             resp_rate=random.randint(23, 30) if sick else random.randint(13, 19),
             spo2=random.randint(88, 93) if sick else random.randint(95, 99),
             temperature_c=round(random.uniform(38.3, 39.6) if sick else random.uniform(36.3, 37.4), 1))
    score, risk, _ = news2(resp_rate=v["resp_rate"], spo2=v["spo2"], on_oxygen=False, systolic_bp=v["systolic_bp"],
                           heart_rate=v["heart_rate"], alert=True, temperature_c=v["temperature_c"])
    db.add(models.Vitals(patient_id=p.id, news2_score=score, risk_level=risk, **v))
    if risk in ("medium", "high"):
        for role in ("doctor", "nurse"):
            notify(db, role, "critical" if risk == "high" else "warning", f"{risk.title()} deterioration risk: {p.full_name}",
                   f"NEWS2 {score}. Review {p.mrn} now.", f"#/patients/{p.id}")
    emit(db, "vitals", f"Vitals recorded, NEWS2 {score} ({risk})", patient_id=p.id)


def _lab(db):
    o = db.scalar(select(models.LabOrder).where(models.LabOrder.status == "ordered"))
    if not o:
        doc, ps = db.scalar(select(models.Doctor)), db.scalars(select(models.Patient)).all()
        if doc and ps:
            t = random.choice(TESTS)
            db.add(models.LabOrder(patient_id=random.choice(ps).id, doctor_id=doc.id, test_name=t[0]))
            emit(db, "lab", f"{t[0]} ordered")
        return
    name, unit, lo, hi, mn, mx = next(t for t in TESTS if t[0] == o.test_name) if any(t[0] == o.test_name for t in TESTS) else TESTS[0]
    val = round(random.uniform(lo, hi) if random.random() < 0.7 else random.uniform(mn, mx), 2)
    o.result_value, o.unit, o.ref_low, o.ref_high = val, unit, lo, hi
    o.flag, o.status = flag_result(val, lo, hi), "completed"
    if o.flag == "critical":
        p = db.get(models.Patient, o.patient_id)
        notify(db, "doctor", "critical", f"Critical lab result: {o.test_name}", f"{p.full_name} ({p.mrn}): {val} {unit}", f"#/patients/{p.id}")
    emit(db, "lab", f"{o.test_name} result entered ({o.flag})", patient_id=o.patient_id)


def _beds(db):
    doc = db.scalar(select(models.Doctor))
    admitted = db.scalars(select(models.Admission).where(models.Admission.status == "admitted")).all()
    free = db.scalars(select(models.Bed).where(models.Bed.status == "available")).all()
    dirty = db.scalars(select(models.Bed).where(models.Bed.status == "cleaning")).all()
    if dirty and random.random() < 0.6:
        b = random.choice(dirty); b.status = "available"
        emit(db, "wards", f"Bed {b.label} is now available")
    elif admitted and (not free or random.random() < 0.4):
        a = random.choice(admitted)
        a.status, a.discharged_at = "discharged", utcnow()
        a.bed.status = "cleaning"
        a.discharge_summary = build_discharge_summary(db, a, "Recovered well.", 7)
        emit(db, "wards", f"Bed {a.bed.label} released for cleaning")
    elif free and doc:
        ps = db.scalars(select(models.Patient)).all()
        busy = {a.patient_id for a in admitted}
        ps = [p for p in ps if p.id not in busy]
        if ps:
            b = random.choice(free); b.status = "occupied"
            db.add(models.Admission(patient_id=random.choice(ps).id, doctor_id=doc.id, bed_id=b.id,
                                    diagnosis=random.choice(["Pneumonia", "Dengue fever", "Fracture, left femur", "Observation after chest pain"])))
            emit(db, "wards", f"Bed {b.label} is now occupied")


ACTIONS = [(_join_queue, 3), (_call_next, 3), (_finish, 2), (_vitals, 4), (_lab, 2), (_beds, 1)]


def tick():
    with SessionLocal() as db:
        fn = random.choices([a for a, _ in ACTIONS], [w for _, w in ACTIONS])[0]
        try:
            fn(db); db.commit()
        except Exception:
            db.rollback(); log.exception("simulation step failed")


async def run():
    log.warning("DEMO_SIMULATION is on: generating fake hospital activity.")
    while True:
        await asyncio.sleep(random.uniform(1.5, 4))
        await asyncio.to_thread(tick)
