from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import (
    Appointment,
    Customer,
    Masseur,
    Service,
)

# Időpontok egységes időzónába
def normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value

    return value.astimezone(timezone.utc).replace(tzinfo=None)


# Időintervallum átfedés
def intervals_overlap(
    start1: datetime,
    end1: datetime,
    start2: datetime,
    end2: datetime,
) -> bool:
    return start1 < end2 and start2 <= end1


# Foglalások kezelése
class BookingService:

    def __init__(self, session: Session):
        self.session = session

    def create_appointment(
        self,
        customer_id: int,
        masseur_id: int,
        service_id: int,
        start_at: datetime,
    ) -> Appointment:

        # Vendég ellenőrzése
        customer = self.session.get(Customer, customer_id)

        if customer is None:
            raise ValueError("A vendég nem található.")

        # Masszőr ellenőrzése
        masseur = self.session.get(Masseur, masseur_id)

        if masseur is None or not masseur.active:
            raise ValueError("A masszőr nem található vagy nem aktív.")

        # Szolgáltatás ellenőrzése
        service = self.session.get(Service, service_id)

        if service is None or not service.active:
            raise ValueError("A szolgáltatás nem található vagy nem aktív.")

        # Időpontok kiszámítása
        start_at = normalize_datetime(start_at)

        end_at = start_at + timedelta(minutes=service.duration)

        # Meglévő foglalűsok egy masszőrnek
        statement = (
            select(Appointment, Service.duration)
            .join(Service, Appointment.service_id == Service.id)
            .where(
                Appointment.masseur_id == masseur_id,
                Appointment.status == "booked",
            )
        )

        existing_appointments = self.session.execute(statement)

        # Ütközésvizsgálat
        for appointment, duration in existing_appointments:

            existing_start = normalize_datetime(appointment.start_at)

            existing_end = existing_start + timedelta(minutes=duration)

            if intervals_overlap(
                start_at,
                end_at,
                existing_start,
                existing_end,
            ):
                raise ValueError(
                    "A kiválasztott időpont már foglalt ennél a masszőrnél."
                )

        # Új
        appointment = Appointment(
            customer_id=customer_id,
            masseur_id=masseur_id,
            service_id=service_id,
            start_at=start_at,
            status="booked",
        )

        try:
            self.session.add(appointment)
            self.session.commit()
            self.session.refresh(appointment)

        except Exception:
            self.session.rollback()
            raise

        return appointment