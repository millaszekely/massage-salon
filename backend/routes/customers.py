from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_session, get_write_session
from backend.models import Customer
from backend.schemas import CustomerCreate, CustomerOut


router = APIRouter(
    prefix="/customers",
    tags=["Customers"]
)


# Vendégek lekérdezése
@router.get("/", response_model=list[CustomerOut])
def get_customers(session: Session = Depends(get_session)):

    statement = select(Customer)

    customers = session.scalars(statement).all()

    return customers

@router.post("/", response_model=CustomerOut, status_code=201)
def create_customer(
    customer_data: CustomerCreate,
    session: Session = Depends(get_write_session)
):

    customer = Customer(
        name=customer_data.name,
        email=customer_data.email,
        phone=customer_data.phone
    )

    session.add(customer)

    try:
        session.commit()
        session.refresh(customer)

    except Exception:
        session.rollback()
        raise HTTPException(
            status_code=500,
            detail="Nem sikerült létrehozni a vendéget."
        )

    return customer