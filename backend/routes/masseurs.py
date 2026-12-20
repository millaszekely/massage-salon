from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_session, get_write_session
from backend.models import Masseur
from backend.schemas import MasseurCreate, MasseurOut


router = APIRouter(
    prefix="/masseurs",
    tags=["Masseurs"]
)


# Masszőrök lekérdezése
@router.get("/", response_model=list[MasseurOut])
def get_masseurs(session: Session = Depends(get_session)):

    statement = select(Masseur).where(Masseur.active == True)

    masseurs = session.scalars(statement).all()

    return masseurs

@router.post("/", response_model=MasseurOut, status_code=201)
def create_masseur(
    masseur_data: MasseurCreate,
    session: Session = Depends(get_write_session)
):

    masseur = Masseur(
        name=masseur_data.name
    )

    session.add(masseur)

    try:
        session.commit()
        session.refresh(masseur)

    except Exception:
        session.rollback()
        raise HTTPException(
            status_code=500,
            detail="Nem sikerült létrehozni a masszőrt."
        )

    return masseur