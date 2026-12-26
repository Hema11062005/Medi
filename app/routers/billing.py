import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..events import emit
from ..models import Role
from ..security import audit, require_roles

router = APIRouter(prefix="/billing", tags=["billing"])
BILLERS = (Role.receptionist,)


def _invoice(db: Session, invoice_id: int) -> models.Invoice:
    inv = db.get(models.Invoice, invoice_id)
    if not inv:
        raise HTTPException(404, "Invoice not found")
    return inv


@router.post("/invoices", response_model=schemas.InvoiceOut, status_code=201)
def create_invoice(data: schemas.InvoiceCreate, db: Session = Depends(get_db), user=Depends(require_roles(*BILLERS))):
    if not db.get(models.Patient, data.patient_id):
        raise HTTPException(404, "Patient not found")
    subtotal = sum(i.quantity * i.unit_price for i in data.items)
    total = round(subtotal * (1 - data.discount_pct / 100) * (1 + data.tax_pct / 100), 2)
    inv = models.Invoice(patient_id=data.patient_id, total=total, discount_pct=data.discount_pct,
                         tax_pct=data.tax_pct, items=[models.InvoiceItem(**i.model_dump()) for i in data.items])
    db.add(inv)
    emit(db, "billing", "New invoice created")
    audit(db, user, "invoice.create", f"patient={data.patient_id} total={total}")
    db.commit()
    db.refresh(inv)
    return inv


@router.get("/invoices", response_model=list[schemas.InvoiceOut])
def list_invoices(patient_id: int | None = None, status: str | None = None, db: Session = Depends(get_db),
                  user=Depends(require_roles(*BILLERS))):
    stmt = select(models.Invoice)
    if patient_id:
        stmt = stmt.where(models.Invoice.patient_id == patient_id)
    if status:
        stmt = stmt.where(models.Invoice.status == status)
    return db.scalars(stmt.order_by(models.Invoice.id.desc())).all()


@router.post("/invoices/{invoice_id}/pay", response_model=schemas.InvoiceOut)
def pay(invoice_id: int, data: schemas.PaymentIn, db: Session = Depends(get_db), user=Depends(require_roles(*BILLERS))):
    """Record a (possibly partial) payment."""
    inv = _invoice(db, invoice_id)
    if inv.status == "paid":
        raise HTTPException(409, "Invoice already paid")
    if round(data.amount, 2) > inv.balance_due:
        raise HTTPException(422, f"Amount exceeds balance due ({inv.balance_due:.2f})")
    inv.payments.append(models.Payment(amount=round(data.amount, 2), method=data.method))
    inv.amount_paid = round(inv.amount_paid + data.amount, 2)
    inv.refresh_status()
    emit(db, "billing", f"Payment received on invoice #{invoice_id}")
    audit(db, user, "invoice.pay", f"{invoice_id} amount={data.amount} {data.method}")
    db.commit()
    db.refresh(inv)
    return inv


@router.post("/invoices/{invoice_id}/claim", response_model=schemas.InvoiceOut)
def submit_claim(invoice_id: int, data: schemas.ClaimIn, db: Session = Depends(get_db),
                 user=Depends(require_roles(*BILLERS))):
    """Send part of the bill to the patient's insurer."""
    inv = _invoice(db, invoice_id)
    if inv.status == "paid":
        raise HTTPException(409, "Invoice already paid")
    if inv.claim_status in ("submitted", "approved"):
        raise HTTPException(409, f"A claim is already {inv.claim_status}")
    if data.amount > inv.total - inv.amount_paid:
        raise HTTPException(422, "Claim exceeds the unpaid amount")
    inv.insurance_provider, inv.insurance_claim, inv.claim_status = data.provider, round(data.amount, 2), "submitted"
    audit(db, user, "claim.submit", f"invoice={invoice_id} {data.provider} {data.amount}")
    db.commit()
    db.refresh(inv)
    return inv


@router.post("/invoices/{invoice_id}/claim/decision", response_model=schemas.InvoiceOut)
def decide_claim(invoice_id: int, data: schemas.ClaimDecision, db: Session = Depends(get_db),
                 user=Depends(require_roles(*BILLERS))):
    inv = _invoice(db, invoice_id)
    if inv.claim_status != "submitted":
        raise HTTPException(409, "No submitted claim to decide")
    inv.claim_status = "approved" if data.approved else "rejected"
    if not data.approved:
        inv.insurance_claim = 0
    inv.refresh_status()
    audit(db, user, "claim.decision", f"invoice={invoice_id} {inv.claim_status}")
    db.commit()
    db.refresh(inv)
    return inv


@router.get("/export.csv")
def export_csv(db: Session = Depends(get_db), user=Depends(require_roles(*BILLERS))):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["invoice_id", "patient_id", "date", "status", "subtotal", "discount_pct", "tax_pct", "total",
                "amount_paid", "insurance_provider", "claim_status", "balance_due"])
    for i in db.scalars(select(models.Invoice).order_by(models.Invoice.id)).all():
        w.writerow([i.id, i.patient_id, i.created_at.date(), i.status, i.subtotal, i.discount_pct, i.tax_pct,
                    i.total, i.amount_paid, i.insurance_provider or "", i.claim_status, i.balance_due])
    audit(db, user, "billing.export")
    db.commit()
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=invoices.csv"})
