"""Prescription safety checks: allergy match and a small drug-interaction table.

The interaction table is a starter set for demonstration. Replace it with a licensed
drug database (e.g. RxNorm/DrugBank/openFDA) before any real clinical use.
"""

INTERACTIONS = {
    frozenset({"warfarin", "aspirin"}): "Increased bleeding risk",
    frozenset({"sildenafil", "nitroglycerin"}): "Severe hypotension",
    frozenset({"simvastatin", "clarithromycin"}): "Raised statin levels (myopathy risk)",
    frozenset({"lisinopril", "spironolactone"}): "Hyperkalaemia risk",
    frozenset({"metformin", "contrast dye"}): "Lactic acidosis risk",
}


def check_prescription(medicine: str, allergies: str, current_medicines: list[str]) -> list[str]:
    warnings = []
    med = medicine.lower().strip()
    for allergy in (a.strip().lower() for a in allergies.split(",") if a.strip()):
        if allergy in med or med in allergy:
            warnings.append(f"ALLERGY: patient is allergic to '{allergy}'")
    for other in current_medicines:
        pair = frozenset({med, other.lower().strip()})
        if pair in INTERACTIONS:
            warnings.append(f"INTERACTION with {other}: {INTERACTIONS[pair]}")
    return warnings
