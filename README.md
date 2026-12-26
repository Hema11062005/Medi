# MediSync

A hospital management system: FastAPI + SQLAlchemy backend, and a live, role-aware web app served by the same process (no Node build step).

## What it does
| Area | Features |
|---|---|
| Sign-in and roles | JWT login, seven roles (admin, CEO, doctor, nurse, front desk, pharmacist, lab technician), account lockout after 5 bad passwords, admin can disable or unlock staff, full audit trail |
| Patients | Auto MRN, search, allergies, emergency contact, one-page timeline of everything that happened to a patient |
| OPD queue | Walk-in tokens (G-001, C-002…) ordered by urgency then arrival; urgency is suggested from the complaint; live wait timers; urgent arrivals alert doctors |
| Appointments | Booking with double-booking protection, free-slot finder, check-in / no-show flow |
| Vitals and early warning | NEWS2 score on every vitals entry, live ECG-style monitor, watchlist of patients at risk, alerts to doctors and nurses |
| Wards and beds | Ward and bed map, admit, discharge with an auto-built discharge summary, cleaning status |
| Pharmacy | Stock, batch and expiry tracking, restock, low-stock alerts, allergy and interaction check before a prescription is saved (override is audited), expired batches cannot be dispensed |
| Laboratory | Orders, result entry, normal / low / high / critical flag, critical results alert doctors |
| Billing | Invoices with discount and tax, part payments, insurance claims (submit, approve, reject), CSV export |
| Live updates | Server-sent events push changes to every open screen, a live activity feed, animated queue, beds and counters |
| Reporting lines and team calls | Each person has a position, department and a manager. Anyone with people below them can page them from the portal (routine, urgent or emergency), see who is on duty, and the person gets a ringing pop-up they acknowledge. Off-duty staff are only reachable by an emergency call. These are in-portal pages, not voice or video calls |
| Emergency alerts | Doctors, nurses, front desk and the CEO can raise Code Blue, rapid response, stroke, trauma, fire or security for a case, to their team, all on-duty clinicians, or everyone. Recipients get a full-screen alert with an optional alarm, reply with ETA or on scene, and a banner shows on every screen until it is resolved. Patient details only show to people involved. Time to first response is recorded |
| CEO workforce | The CEO sees every worker, the reporting tree, and each position's required headcount against people filled, with the gap and the qualification needed. Click View workers to see who fills a position |
| Admin | Staff accounts, positions and reporting lines, doctors, audit trail, KPI dashboard and charts |

## Run it
```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # set SECRET_KEY, then load it (see below)
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000. On first run the sign-in page asks you to create the administrator account. API docs are at `/docs` and the contract is in `openapi.json`.

Load `.env` with `uvicorn app.main:app --reload --env-file .env` (needs `pip install python-dotenv`), or export the variables yourself.

### Try it with demo data and live activity
```bash
python -m app.seed                 # demo staff, doctors, patients, wards, medicines
DEMO_SIMULATION=1 uvicorn app.main:app --reload
```
Windows PowerShell: `$env:DEMO_SIMULATION="1"; uvicorn app.main:app --reload`

The simulator invents walk-ins, vitals, lab results and bed moves every few seconds so every screen moves. Demo logins (password `Demo@1234`): `admin@`, `ceo@`, `doctor@`, `nurse@`, `reception@`, `pharmacy@`, `lab@` all at `hospital.example.com`. Open two roles in two browser windows to watch alerts arrive. **Use demo data and the simulator on a throwaway database only.**

**Upgrading from an earlier copy:** the tables gained columns (position, manager, duty, calls, emergency alerts). `create_all` does not alter existing tables, so delete the old `medisync.db` (or point `DATABASE_URL` at a new file) and run the seed again. Move to Alembic migrations before real use.

## Tests
```bash
pytest -q
```

## Project layout
```
app/main.py            app, routers, static frontend
app/models.py          database tables
app/routers/           one file per module (queue, wards, billing, ...)
app/clinical/          NEWS2, triage rules, prescription safety checks
app/events.py          realtime hub (publishes after each commit)
app/simulate.py        demo traffic generator
frontend/              index.html, styles.css, app.js (core), pages.js (screens)
tests/                 pytest suite
```

## Before real patient data
This is a complete working system for learning and portfolio use. Before it holds real records you would need to:
1. Move from SQLite to PostgreSQL (`DATABASE_URL`) and add Alembic migrations.
2. Replace the starter interaction table in `app/clinical/safety.py` with a licensed drug database.
3. Run behind HTTPS, add refresh tokens and rate limiting, and encrypt data at rest.
4. Replace the in-process event hub with Redis pub/sub if you run more than one worker.
5. Have clinicians review the triage rules and NEWS2 thresholds. They are decision support, not a certified medical device.
