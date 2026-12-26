"""Symptom triage (ESI-style 1-5). Rule-based and explainable; decision *support* only."""
from .risk import news2

LABELS = {1: "Resuscitation", 2: "Emergent", 3: "Urgent", 4: "Less urgent", 5: "Non-urgent"}
DISCLAIMER = "Decision-support only. A qualified clinician must confirm triage."

RULES = [  # (level, department, keywords)
    (1, "Emergency", ["cardiac arrest", "unresponsive", "not breathing", "severe bleeding", "anaphylaxis"]),
    (2, "Cardiology", ["chest pain", "crushing chest", "palpitations with fainting"]),
    (2, "Neurology", ["facial droop", "slurred speech", "stroke", "seizure", "sudden weakness"]),
    (2, "Emergency", ["difficulty breathing", "shortness of breath", "suicidal", "overdose"]),
    (3, "Gastroenterology", ["vomiting blood", "severe abdominal pain", "abdominal pain"]),
    (3, "Orthopedics", ["fracture", "broken bone", "deformity"]),
    (3, "General Medicine", ["high fever", "dehydration", "persistent vomiting"]),
    (4, "Orthopedics", ["sprain", "back pain", "joint pain"]),
    (4, "ENT", ["ear pain", "sore throat", "sinus"]),
    (4, "Dermatology", ["rash", "itching", "skin lesion"]),
    (4, "General Medicine", ["fever", "cough", "headache", "nausea"]),
]


def triage(symptoms: list[str], age: int, vitals: dict | None = None):
    text = " ; ".join(s.lower().strip() for s in symptoms)
    level, dept, reasons = 5, "General Medicine", []
    for lvl, d, words in RULES:
        hit = [w for w in words if w in text]
        if hit and lvl < level:
            level, dept = lvl, d
            reasons = [f"Symptom matched: '{hit[0]}'"]
    if vitals:
        score, risk, _ = news2(
            resp_rate=vitals["resp_rate"], spo2=vitals["spo2"], on_oxygen=vitals.get("on_oxygen", False),
            systolic_bp=vitals["systolic_bp"], heart_rate=vitals["heart_rate"],
            alert=vitals.get("alert", True), temperature_c=vitals["temperature_c"])
        if risk == "high" and level > 1:
            level, dept = 1, "Emergency"
            reasons.append(f"NEWS2={score} (high clinical risk)")
        elif risk == "medium" and level > 2:
            level = 2
            reasons.append(f"NEWS2={score} (medium risk, urgent review)")
    if age < 1 or age >= 80:
        if level > 2 and level < 5:
            level -= 1
            reasons.append("Escalated one level for age (infant/elderly)")
    if not reasons:
        reasons.append("No high-acuity indicators found")
    return {"level": level, "label": LABELS[level], "department": dept,
            "reasons": reasons, "disclaimer": DISCLAIMER}
