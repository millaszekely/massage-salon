from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_session, get_write_session
from backend.models import Service
from backend.schemas import ServiceCreate, ServiceOut


router = APIRouter(
    prefix="/services",
    tags=["Services"]
)


#Szolgáltatások lekérdezése
@router.get("/", response_model=list[ServiceOut])
def get_services(session: Session = Depends(get_session)):

    statement = select(Service).where(Service.active == True)

    services = session.scalars(statement).all()

    return services


# Új szolgáltatás
@router.post("/", response_model=ServiceOut, status_code=201)
def create_service(
    service_data: ServiceCreate,
    session: Session = Depends(get_write_session)
):

    service = Service(
        name=service_data.name,
        description=service_data.description,
        duration=service_data.duration,
        price=service_data.price
    )

    session.add(service)

    try:
        session.commit()
        session.refresh(service)

    except Exception:
        session.rollback()
        raise HTTPException(
            status_code=500,
            detail="Nem sikerült létrehozni a szolgáltatást."
        )

    return service