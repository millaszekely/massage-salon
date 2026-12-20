import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.database import Base, engine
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
        "application": "Masszázs Szalon"
    }

from backend.database import engine
from sqlalchemy import text

@app.get("/db-check")
def db_check():
    with engine.connect() as connection:
        database = connection.execute(
            text("SELECT current_database()")
        ).scalar()

        counts = {}

        for table in ["customers", "masseurs", "services", "appointments"]:
            counts[table] = connection.execute(
                text(f"SELECT COUNT(*) FROM {table}")
            ).scalar()

    return {
        "database": database,
        "records": counts
    }