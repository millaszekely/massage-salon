import os
from pathlib import Path

from sqlalchemy import create_engine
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