import os
import logging

from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy import text

from backend.models import (
    Customer,
    Masseur,
    Service,
    Appointment,
)

logger = logging.getLogger(__name__)

# A projekt gyökérmappájában található .env betöltése
BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

# Helyi SQLite adatbázis
SQLITE_PATH = BASE_DIR / "backend" / "massage_salon.db"

# Eredeti Neon PostgreSQL adatbázis
POSTGRES_URL = os.getenv("NEON_DATABASE_URL")


def migrate_database():
    """Adatok átvitele SQLite adatbázisból PostgreSQL-be."""

    if not POSTGRES_URL:
        raise ValueError(
            "Hiányzik a NEON_DATABASE_URL konfiguráció."
        )

    if not SQLITE_PATH.exists():
        raise FileNotFoundError(
            f"A helyi adatbázis nem található: {SQLITE_PATH}"
        )

    # Adatbázis-kapcsolatok létrehozása
    sqlite_engine = create_engine(
        f"sqlite:///{SQLITE_PATH}"
    )

    postgres_engine = create_engine(
        POSTGRES_URL
    )

    # Táblák létrehozása a PostgreSQL adatbázisban
    from backend.database import Base

    Base.metadata.create_all(postgres_engine)

    # Kapcsolatok megnyitása
    with Session(sqlite_engine) as source:
        with Session(postgres_engine) as target:

            try:
                # Adatok beolvasása a helyi adatbázisból
                customers = source.scalars(
                    select(Customer)
                ).all()

                masseurs = source.scalars(
                    select(Masseur)
                ).all()

                services = source.scalars(
                    select(Service)
                ).all()

                appointments = source.scalars(
                    select(Appointment)
                ).all()

                # Vendégek átvitele
                for item in customers:
                    target.add(
                        Customer(
                            id=item.id,
                            name=item.name,
                            email=item.email,
                            phone=item.phone,
                        )
                    )

                # Masszőrök átvitele
                for item in masseurs:
                    target.add(
                        Masseur(
                            id=item.id,
                            name=item.name,
                            active=item.active,
                        )
                    )

                # Szolgáltatások átvitele
                for item in services:
                    target.add(
                        Service(
                            id=item.id,
                            name=item.name,
                            description=item.description,
                            duration=item.duration,
                            price=item.price,
                            active=item.active,
                        )
                    )

                # Foglalások átvitele
                for item in appointments:
                    target.add(
                        Appointment(
                            id=item.id,
                            customer_id=item.customer_id,
                            masseur_id=item.masseur_id,
                            service_id=item.service_id,
                            start_at=item.start_at,
                            status=item.status,
                        )
                    )
                # PostgreSQL automatikus ID-számlálók frissítése
                for table in [
                    "customers",
                    "masseurs",
                    "services",
                    "appointments",
                ]:
                    target.execute(
                        text(
                            f"""
                            SELECT setval(
                                pg_get_serial_sequence('{table}', 'id'),
                                COALESCE((SELECT MAX(id) FROM {table}), 1),
                                EXISTS(SELECT 1 FROM {table})
                            )
                            """
                        )
                    )
                # Minden adat mentése egy tranzakcióban
                target.commit()

                logger.info(
                    "Adatbázis-migráció sikeresen befejeződött."
                )

                print("Migráció sikeres!")
                print(f"Vendégek: {len(customers)}")
                print(f"Masszőrök: {len(masseurs)}")
                print(f"Szolgáltatások: {len(services)}")
                print(f"Foglalások: {len(appointments)}")

            except Exception:
                target.rollback()

                logger.exception(
                    "Adatbázis-migráció sikertelen."
                )

                raise

    sqlite_engine.dispose()
    postgres_engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    migrate_database()