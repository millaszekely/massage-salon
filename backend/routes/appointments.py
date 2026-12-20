from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_session, get_write_session
from backend.models import Appointment
from backend.schemas import AppointmentCreate, AppointmentOut
from backend.services.booking_service import BookingService


router = APIRouter(
    prefix="/appointments",
    tags=["Appointments"]
)

# Új foglalás
@router.post("/", response_model=AppointmentOut, status_code=201)
def create_appointment(
    appointment_data: AppointmentCreate,
    session: Session = Depends(get_write_session)
):

    booking_service = BookingService(session)

    try:
        appointment = booking_service.create_appointment(
            customer_id=appointment_data.customer_id,
            masseur_id=appointment_data.masseur_id,
            service_id=appointment_data.service_id,
            start_at=appointment_data.start_at
        )

        return appointment

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )


# Foglalások lekérdezése
@router.get("/", response_model=list[AppointmentOut])
def get_appointments(session: Session = Depends(get_session)):

    statement = select(Appointment).order_by(Appointment.start_at)

    appointments = session.scalars(statement).all()

    return appointments


# lemondás
@router.delete("/{appointment_id}")
def cancel_appointment(
    appointment_id: int,
    session: Session = Depends(get_write_session)
):

    appointment = session.get(Appointment, appointment_id)

    if appointment is None:
        raise HTTPException(
            status_code=404,
            detail="A foglalás nem található."
        )

    if appointment.status == "cancelled":
        raise HTTPException(
            status_code=400,
            detail="Ez a foglalás már le van mondva."
        )

    appointment.status = "cancelled"

    session.commit()

    return {
        "message": "A foglalás sikeresen lemondva."
    }