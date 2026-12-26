"""Patient handover summary built from structured records.

Deliberately template-based: no patient data leaves the system.
"""


def summarize(facts: dict) -> dict:
    lines = [f"{facts['name']} ({facts['age']}y, {facts['gender']}), MRN {facts['mrn']}."]
    lines.append(f"Allergies: {facts['allergies'] or 'none recorded'}.")
    if facts.get("latest_vitals"):
        v = facts["latest_vitals"]
        lines.append(f"Latest vitals: HR {v['hr']}, BP {v['bp']}, SpO2 {v['spo2']}%, "
                     f"NEWS2 {v['news2']} ({v['risk']} risk).")
    lines.append(f"Prescribed medicines: {', '.join(facts['medicines']) or 'none'}.")
    if facts["abnormal_labs"]:
        lines.append("Abnormal labs: " + "; ".join(facts["abnormal_labs"]) + ".")
    return {"summary": " ".join(lines)}
