"""Early-warning score: NEWS2 (Royal College of Physicians), SpO2 scale 1.

Deterministic and explainable by design: clinicians can audit every point.
"""


def _band(value, bands):
    for lo, hi, pts in bands:
        if lo <= value <= hi:
            return pts
    return 0


def news2(*, resp_rate, spo2, on_oxygen, systolic_bp, heart_rate, alert, temperature_c) -> tuple[int, str, dict]:
    parts = {
        "resp_rate": _band(resp_rate, [(0, 8, 3), (9, 11, 1), (12, 20, 0), (21, 24, 2), (25, 999, 3)]),
        "spo2": _band(spo2, [(0, 91, 3), (92, 93, 2), (94, 95, 1), (96, 100, 0)]),
        "oxygen": 2 if on_oxygen else 0,
        "systolic_bp": _band(systolic_bp, [(0, 90, 3), (91, 100, 2), (101, 110, 1), (111, 219, 0), (220, 999, 3)]),
        "heart_rate": _band(heart_rate, [(0, 40, 3), (41, 50, 1), (51, 90, 0), (91, 110, 1), (111, 130, 2), (131, 999, 3)]),
        "consciousness": 0 if alert else 3,
        "temperature": 3 if temperature_c <= 35.0 else 1 if temperature_c <= 36.0 else
                       0 if temperature_c <= 38.0 else 1 if temperature_c <= 39.0 else 2,
    }
    total = sum(parts.values())
    if total >= 7:
        level = "high"
    elif total >= 5:
        level = "medium"
    elif any(v == 3 for v in parts.values()):
        level = "medium"  # single red score => urgent clinical review
    else:
        level = "low"
    return total, level, parts
