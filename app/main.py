import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .database import Base, engine
from .routers import (admin, appointments, auth, billing, clinical, doctors,
                      emergency, events, lab, notifications, patients, pharmacy, queue, staff, wards)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    sim = None
    if os.getenv("DEMO_SIMULATION") == "1":
        from . import simulate
        sim = asyncio.create_task(simulate.run())
    yield
    if sim:
        sim.cancel()


app = FastAPI(
    title="MediSync",
    version="2.0.0",
    description="Hospital management system: patients, OPD queue, appointments, wards and admissions, "
                "pharmacy, lab, billing with insurance claims, alerts and audit trail.",
    lifespan=lifespan,
)

for r in (auth, patients, doctors, appointments, queue, wards, pharmacy, lab, billing,
          clinical, notifications, admin, events, staff, emergency):
    app.include_router(r.router)


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok"}


# Web app. Mounted last so API routes always win.
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
