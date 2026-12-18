from datetime import datetime

import pytest

from backend.services.booking_service import intervals_overlap

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.database import Base
from backend.models import Customer, Masseur, Service
from backend.services.booking_service import BookingService


# Időpont ütközés
@pytest.mark.parametrize(
    "start1, end1, start2, end2, expected",
    [
        # Teljes átfedés
        ("10:00", "11:00", "10:30", "11:30", True),

        # Pontosan egymás után 
        ("10:00", "11:00", "11:00", "12:00", False),

        # Egymás előtti időpontok
        ("10:00", "11:00", "09:00", "10:00", False),

        # A második időpont teljesen az elsőn belül van
        ("10:00", "12:00", "10:30", "11:00", True),

        # Az első időpont teljesen a másodikban van
        ("10:30", "11:00", "10:00", "12:00", True),
    ]
)
def test_intervals_overlap(start1, end1, start2, end2, expected):

    date = "2026-12-17 "

    start1 = datetime.fromisoformat(date + start1)
    end1 = datetime.fromisoformat(date + end1)
    start2 = datetime.fromisoformat(date + start2)
    end2 = datetime.fromisoformat(date + end2)

    result = intervals_overlap(start1, end1, start2, end2)

    assert result == expected

# Tesztadatbázis 
@pytest.fixture
def session():

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool
    )

    Base.metadata.create_all(bind=test_engine)

    with Session(test_engine) as test_session:
        yield test_session

    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()

@pytest.fixture
def test_data(session):

    customer = Customer(
        name="Teszt Elek",
        email="teszt@example.com",
        phone="+36301234567"
    )

    masseur = Masseur(name="Teszt Anna")

    service = Service(
        name="Svédmasszázs",
        description="Teszt szolgáltatás",
        duration=60,
        price=12000
    )

    session.add_all([customer, masseur, service])
    session.commit()

    return customer, masseur, service


# Sikeres foglalás 
def test_create_appointment(session, test_data):

    customer, masseur, service = test_data

    booking_service = BookingService(session)

    appointment = booking_service.create_appointment(
        customer_id=customer.id,
        masseur_id=masseur.id,
        service_id=service.id,
        start_at=datetime(2026, 12, 20, 10, 0)
    )

    assert appointment.id is not None
    assert appointment.status == "booked"
    assert appointment.customer_id == customer.id


# Vendég
def test_create_appointment_customer(session, test_data):

    _, masseur, service = test_data

    booking_service = BookingService(session)

    with pytest.raises(ValueError, match="A vendég nem található."):
        booking_service.create_appointment(
            customer_id=999,
            masseur_id=masseur.id,
            service_id=service.id,
            start_at=datetime(2026, 12, 20, 10, 0)
        )

def test_create_appointment_overlap(session, test_data):

    customer, masseur, service = test_data

    booking_service = BookingService(session)

    # Első foglalás
    booking_service.create_appointment(
        customer_id=customer.id,
        masseur_id=masseur.id,
        service_id=service.id,
        start_at=datetime(2026, 12, 20, 10, 0)
    )

    # Második, ütköző foglalás
    with pytest.raises(
        ValueError,
        match="A kiválasztott időpont már foglalt ennél a masszőrnél."
    ):
        booking_service.create_appointment(
            customer_id=customer.id,
            masseur_id=masseur.id,
            service_id=service.id,
            start_at=datetime(2026, 12, 20, 10, 30)
        )