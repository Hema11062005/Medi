"""Load demo data so the web app is usable immediately.

    python -m app.seed

Only runs on an empty database. Every demo account uses the password below,
so never run this against a real deployment.
"""
from datetime import date, datetime, timedelta

from sqlalchemy import select

from . import models
from .database import Base, SessionLocal, engine
from .security import hash_password

PASSWORD = "Demo@1234"


def run():
    Base.metadata.create_all(engine)
    db = SessionLocal()
    if db.scalar(select(models.User)):
        print("Database already has users. Seed skipped.")
        return
    def staff(email, name, role, position, dept, boss=None):
        u = models.User(email=email, full_name=name, role=models.Role(role), position=position, department=dept,
                        manager_id=boss.id if boss else None, hashed_password=hash_password(PASSWORD))
        db.add(u); db.flush()
        return u
    d = "@hospital.example.com"
    ceo = staff("ceo" + d, "Charan Mehta", "ceo", "Chief Executive Officer", "Administration")
    admin = staff("admin" + d, "Meera Admin", "admin", "Hospital Administrator", "Administration", ceo)
    doc = staff("doctor" + d, "Dr. Arjun Rao", "doctor", "Consultant Physician", "Medicine", ceo)
    doc2 = staff("doctor2" + d, "Dr. Sana Iyer", "doctor", "Consultant Physician", "Medicine", ceo)
    staff("nurse" + d, "Nisha Nurse", "nurse", "Staff Nurse", "Nursing", doc)
    staff("nurse2" + d, "Omar Nurse", "nurse", "Staff Nurse", "Nursing", doc)
    staff("nurse3" + d, "Tina Nurse", "nurse", "Staff Nurse", "Nursing", doc2)
    staff("pharmacy" + d, "Priya Pharmacist", "pharmacist", "Pharmacist", "Pharmacy", doc)
    staff("lab" + d, "Lakshmi Lab", "lab_tech", "Lab Technician", "Laboratory", doc)
    staff("reception" + d, "Ravi Reception", "receptionist", "Front Desk Executive", "Reception", admin)
    db.add_all([models.PositionRequirement(position=p, department=dp, required_count=n, qualification=q) for p, dp, n, q in [
        ("Consultant Physician", "Medicine", 3, "MBBS, MD (Medicine), 3+ years"), ("Staff Nurse", "Nursing", 6, "B.Sc Nursing, state registration"),
        ("Pharmacist", "Pharmacy", 2, "B.Pharm, registered pharmacist"), ("Lab Technician", "Laboratory", 2, "DMLT or B.Sc MLT"),
        ("Front Desk Executive", "Reception", 1, "Graduate, good communication")]])

    docs = [models.Doctor(full_name=n, specialization=s, department=d) for n, s, d in [
        ("Dr. Arjun Rao", "Cardiology", "Cardiology"), ("Dr. Sana Iyer", "General Medicine", "General Medicine"),
        ("Dr. Kiran Das", "Orthopedics", "Orthopedics"), ("Dr. Meena Pillai", "Neurology", "Neurology")]]
    pts = [models.Patient(mrn=f"MRN-DEMO{i:04d}", full_name=n, date_of_birth=dob, gender=g, phone=ph,
                          blood_group=bg, allergies=al) for i, (n, dob, g, ph, bg, al) in enumerate([
        ("Asha Krishnan", date(1970, 5, 1), "Female", "9876500001", "B+", "penicillin"),
        ("Rahul Verma", date(1988, 11, 23), "Male", "9876500002", "O+", ""),
        ("Fatima Sheikh", date(1955, 2, 14), "Female", "9876500003", "A-", "sulfa"),
        ("Joseph Thomas", date(2001, 7, 9), "Male", "9876500004", "AB+", ""),
        ("Lakshmi Narayanan", date(1948, 9, 30), "Female", "9876500005", "O-", "aspirin")], 1)]
    meds = [models.Medicine(name=n, stock=s, unit_price=p, reorder_level=r, batch_no=b, expiry_date=e) for n, s, p, r, b, e in [
        ("Paracetamol 500mg", 400, 1.5, 100, "PCM-2406", date.today() + timedelta(days=400)),
        ("Amoxicillin 500mg", 60, 6.0, 80, "AMX-2311", date.today() + timedelta(days=200)),
        ("Aspirin 75mg", 15, 0.8, 50, "ASP-2301", date.today() + timedelta(days=30)),
        ("Warfarin 5mg", 120, 3.2, 40, "WAR-2402", date.today() + timedelta(days=300)),
        ("Metformin 500mg", 250, 1.1, 100, "MET-2405", date.today() + timedelta(days=500))]]
    wards = []
    for name, kind, n in [("General Ward A", "general", 6), ("ICU", "icu", 4), ("Maternity", "maternity", 4)]:
        w = models.Ward(name=name, kind=kind)
        w.beds = [models.Bed(label=f"{name.split()[0][:3].upper()}-{i + 1:02d}") for i in range(n)]
        wards.append(w)
    db.add_all(docs + pts + meds + wards)
    db.commit()

    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    for i, (p, d) in enumerate([(pts[0], docs[0]), (pts[1], docs[1]), (pts[2], docs[2])]):
        db.add(models.Appointment(patient_id=p.id, doctor_id=d.id, scheduled_at=now + timedelta(hours=i + 1),
                                  reason=["Chest discomfort follow-up", "Fever for 3 days", "Knee pain"][i]))
    db.commit()
    print(f"Seeded. Log in with admin@hospital.example.com / {PASSWORD} (also ceo@, doctor@, nurse@, reception@, pharmacy@, lab@).")


if __name__ == "__main__":
    run()
