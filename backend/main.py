import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.database import Base, engine, initialize_maintenance_state
from backend import models
from backend.routes import services, appointments, customers, masseurs

#Naplózás
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):

    logger.info("Salon API indítása...")

    # Adatbázistáblák létrehozása
    Base.metadata.create_all(bind=engine)
    initialize_maintenance_state(engine)

    logger.info("Adatbázis inicializálva.")

    yield

    logger.info("Salon API leállítása.")


#FastAPI alkalmazás létrehozása
app = FastAPI(
    title="Salon API",
    description="Masszázsszalon időpontfoglaló rendszer",
    version="1.0.0",
    lifespan=lifespan
)

app.include_router(services.router)
app.include_router(appointments.router)
app.include_router(customers.router)
app.include_router(masseurs.router)


#Főoldali végpont
@app.get("/")
def root():
    return {
        "message": "Üdvözöl a Masszázs Szalon API!"
    }


#Állapotellenőrző végpont
@app.get("/health")
def health_check():
    return {
        "status": "ok",
        "application": "Masszázs Szalon",
        "write_gate": "database_row_lock_v1",
    }
