from datetime import datetime

from sqlalchemy import (
    String,
    Integer,
    Float,
    DateTime,
    ForeignKey,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


class MaintenanceState(Base):
    __tablename__ = "maintenance_state"

    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False)


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(150), unique=True)
    phone: Mapped[str] = mapped_column(String(30))

    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="customer"
    )

class Masseur(Base):
    __tablename__ = "masseurs"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    active: Mapped[bool] = mapped_column(default=True)

    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="masseur"
    )

class Service(Base):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(String(500))
    duration: Mapped[int] = mapped_column(Integer)
    price: Mapped[float] = mapped_column(Float)
    active: Mapped[bool] = mapped_column(default=True)

    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="service"
    )

class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(primary_key=True)

    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id")
    )

    masseur_id: Mapped[int] = mapped_column(
        ForeignKey("masseurs.id")
    )

    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id")
    )

    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    status: Mapped[str] = mapped_column(
        String(20),
        default="booked"
    )

    customer: Mapped["Customer"] = relationship(
        back_populates="appointments"
    )

    masseur: Mapped["Masseur"] = relationship(
        back_populates="appointments"
    )

    service: Mapped["Service"] = relationship(
        back_populates="appointments"
    )