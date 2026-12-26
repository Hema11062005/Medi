from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from .models import Role


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- auth / users
class UserCreate(BaseModel):
    email: EmailStr
    full_name: str
    password: str = Field(min_length=8)
    role: Role
    position: str | None = None
    department: str | None = None
    manager_id: int | None = None


class UserOut(ORM):
    id: int
    email: str  # plain str on output so a stored address can never break a response
    full_name: str
    role: Role
    is_active: bool = True
    position: str | None = None
    department: str | None = None
    manager_id: int | None = None
    on_duty: bool = True


class UserAdminUpdate(BaseModel):
    is_active: bool | None = None
    role: Role | None = None
    unlock: bool = False
    position: str | None = None
    department: str | None = None
    manager_id: int | None = None
    clear_manager: bool = False


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---- patients
class PatientCreate(BaseModel):
    full_name: str
    date_of_birth: date
    gender: str
    phone: str | None = None
    blood_group: str | None = None
    allergies: str = ""
    emergency_contact: str | None = None


class PatientOut(PatientCreate, ORM):
    id: int
    mrn: str


# ---- doctors
class DoctorCreate(BaseModel):
    full_name: str
    specialization: str
    department: str


class DoctorOut(DoctorCreate, ORM):
    id: int
    is_available: bool


# ---- appointments
class AppointmentCreate(BaseModel):
    patient_id: int
    doctor_id: int
    scheduled_at: datetime
    duration_min: int = Field(30, ge=5, le=240)
    reason: str = ""


class AppointmentOut(AppointmentCreate, ORM):
    id: int
    status: str
    triage_level: int | None = None


class StatusUpdate(BaseModel):
    status: str = Field(pattern="^(scheduled|checked_in|completed|cancelled|no_show)$")


# ---- queue
class QueueIn(BaseModel):
    patient_id: int
    department: str
    complaint: str = ""
    priority: int | None = Field(None, ge=1, le=5, description="Omit to auto-triage from the complaint")


class QueueStatus(BaseModel):
    status: str = Field(pattern="^(waiting|in_consultation|done|left)$")


# ---- vitals
class VitalsCreate(BaseModel):
    heart_rate: int = Field(ge=0, le=300)
    systolic_bp: int = Field(ge=0, le=300)
    diastolic_bp: int = Field(ge=0, le=200)
    resp_rate: int = Field(ge=0, le=80)
    spo2: int = Field(ge=0, le=100)
    temperature_c: float = Field(ge=25, le=45)
    on_oxygen: bool = False
    alert: bool = True


class VitalsOut(VitalsCreate, ORM):
    id: int
    patient_id: int
    news2_score: int
    risk_level: str
    recorded_at: datetime


# ---- pharmacy
class MedicineCreate(BaseModel):
    name: str
    stock: int = Field(ge=0)
    unit_price: float = Field(ge=0)
    reorder_level: int = 20
    batch_no: str | None = None
    expiry_date: date | None = None


class MedicineOut(MedicineCreate, ORM):
    id: int


class Restock(BaseModel):
    quantity: int = Field(gt=0)
    batch_no: str | None = None
    expiry_date: date | None = None


class PrescriptionCreate(BaseModel):
    patient_id: int
    doctor_id: int
    medicine_id: int
    dosage: str
    quantity: int = Field(gt=0)


class PrescriptionOut(PrescriptionCreate, ORM):
    id: int
    dispensed: bool
    warnings: list[str] = []


# ---- lab
class LabOrderCreate(BaseModel):
    patient_id: int
    doctor_id: int
    test_name: str


class LabResult(BaseModel):
    result_value: float
    unit: str
    ref_low: float
    ref_high: float


class LabOrderOut(ORM):
    id: int
    patient_id: int
    doctor_id: int
    test_name: str
    status: str
    result_value: float | None
    unit: str | None
    ref_low: float | None
    ref_high: float | None
    flag: str | None


# ---- wards
class WardCreate(BaseModel):
    name: str
    kind: str = Field("general", pattern="^(general|icu|emergency|maternity)$")


class BedCreate(BaseModel):
    label: str


class BedStatus(BaseModel):
    status: str = Field(pattern="^(available|cleaning)$")


class AdmitIn(BaseModel):
    patient_id: int
    doctor_id: int
    bed_id: int
    diagnosis: str = ""


class DischargeIn(BaseModel):
    notes: str = ""
    follow_up_days: int = Field(7, ge=0, le=365)


class AdmissionOut(ORM):
    id: int
    patient_id: int
    doctor_id: int
    bed_id: int
    diagnosis: str
    status: str
    admitted_at: datetime
    discharged_at: datetime | None
    discharge_summary: str | None


# ---- billing
class ItemIn(BaseModel):
    description: str
    quantity: int = Field(gt=0)
    unit_price: float = Field(ge=0)


class InvoiceCreate(BaseModel):
    patient_id: int
    items: list[ItemIn] = Field(min_length=1)
    discount_pct: float = Field(0, ge=0, le=100)
    tax_pct: float = Field(0, ge=0, le=100)


class PaymentIn(BaseModel):
    amount: float = Field(gt=0)
    method: str = Field("cash", pattern="^(cash|card|upi|bank)$")


class ClaimIn(BaseModel):
    provider: str
    amount: float = Field(gt=0)


class ClaimDecision(BaseModel):
    approved: bool


class InvoiceOut(ORM):
    id: int
    patient_id: int
    status: str
    subtotal: float
    discount_pct: float
    tax_pct: float
    total: float
    amount_paid: float
    insurance_provider: str | None
    insurance_claim: float
    claim_status: str
    balance_due: float
    created_at: datetime
    items: list[ItemIn]


# ---- notifications
class NotificationOut(ORM):
    id: int
    level: str
    title: str
    body: str
    link: str | None
    is_read: bool
    created_at: datetime


# ---- clinical decision support
class TriageIn(BaseModel):
    symptoms: list[str] = Field(min_length=1)
    age: int = Field(ge=0, le=120)
    vitals: VitalsCreate | None = None


class TriageOut(BaseModel):
    level: int
    label: str
    department: str
    reasons: list[str]
    disclaimer: str


# ---- workforce
class StaffOut(BaseModel):
    id: int
    full_name: str
    email: str
    role: str
    position: str | None
    department: str | None
    manager_id: int | None
    manager_name: str | None
    is_active: bool
    on_duty: bool


class DutyIn(BaseModel):
    on_duty: bool


class RequirementIn(BaseModel):
    position: str = Field(min_length=2)
    department: str = Field(min_length=2)
    required_count: int = Field(ge=0, le=500)
    qualification: str = ""


class RequirementUpdate(BaseModel):
    required_count: int | None = Field(None, ge=0, le=500)
    qualification: str | None = None


class RequirementOut(BaseModel):
    id: int
    position: str
    department: str
    required_count: int
    qualification: str
    filled: int
    gap: int
    status: str  # understaffed / fully staffed / over-staffed


class CallIn(BaseModel):
    to_user_id: int
    message: str = Field(min_length=2, max_length=300)
    urgency: str = Field("routine", pattern="^(routine|urgent|emergency)$")
    location: str | None = Field(None, max_length=80)


class CallOut(BaseModel):
    id: int
    from_user_id: int
    from_name: str
    to_user_id: int
    to_name: str
    message: str
    urgency: str
    location: str | None
    status: str
    created_at: datetime
    acknowledged_at: datetime | None


# ---- emergency alerts
CODE_TYPES = "code_blue|rapid_response|stroke|trauma|fire|security|other"


class AlertIn(BaseModel):
    code_type: str = Field(pattern=f"^({CODE_TYPES})$")
    patient_id: int | None = None
    location: str | None = Field(None, max_length=80, description="Defaults to the patient's bed when admitted")
    details: str = Field("", max_length=400)
    audience: str = Field("clinical", pattern="^(team|clinical|everyone)$")
    confirm: bool = Field(description="Must be true: confirms this is a real emergency")


class AlertRespond(BaseModel):
    status: str = Field(pattern="^(responding|on_scene)$")
    eta_min: int | None = Field(None, ge=0, le=120)


class AlertResolve(BaseModel):
    outcome: str = Field("", max_length=400)
