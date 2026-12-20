import os
from pathlib import Path

from fastapi import Depends, HTTPException
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Session

DB_PATH = Path(__file__).with_name("massage_salon.db")

# Adatbázis-kapcsolat
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    f"sqlite:///{DB_PATH}"
)

connect_args = {}

if DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

# SQLAlchemy
engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args
)

# Base osztály
class Base(DeclarativeBase):
    pass

# Munkamenet
def get_session():
    with Session(engine) as session:
        yield session


def get_write_session(
    session: Session = Depends(get_session),
):
    """Write-gates a request while holding the maintenance row lock."""

    from backend.models import MaintenanceState

    maintenance = session.scalar(
        select(MaintenanceState)
        .where(MaintenanceState.id == 1)
        .with_for_update()
    )

    if maintenance is None:
        session.rollback()
        raise HTTPException(
            status_code=503,
            detail="A karbantartási állapot nincs inicializálva.",
        )

    if maintenance.enabled:
        session.rollback()
        raise HTTPException(
            status_code=503,
            detail="Az alkalmazás karbantartás alatt áll; az írások szünetelnek.",
            headers={"Retry-After": "60"},
        )

    yield session


def initialize_maintenance_state(database_engine=engine) -> None:
    """Creates the singleton maintenance row before the API accepts traffic."""

    from backend.models import MaintenanceState

    with Session(database_engine) as session:
        if session.get(MaintenanceState, 1) is None:
            session.add(MaintenanceState(id=1, enabled=False))
            session.commit()


def set_maintenance_mode(database_url: str | Engine, enabled: bool) -> None:
    """Atomically switches the database write gate after active writers finish."""

    from backend.models import MaintenanceState

    owns_engine = isinstance(database_url, str)
    maintenance_engine = (
        create_engine(database_url) if owns_engine else database_url
    )
    try:
        with Session(maintenance_engine) as session:
            try:
                state = session.scalar(
                    select(MaintenanceState)
                    .where(MaintenanceState.id == 1)
                    .with_for_update()
                )
                if state is None:
                    raise RuntimeError(
                        "A karbantartási zársor nem található. "
                        "Előbb telepítsd az API karbantartási támogatását."
                    )

                state.enabled = enabled
                session.commit()
            except Exception:
                session.rollback()
                raise
    finally:
        if owns_engine:
            maintenance_engine.dispose()