from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, EmailStr

#Vendégek
class CustomerCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    phone: str = Field(min_length=6, max_length=20, pattern=r"^\+?\d{6,20}$")


class CustomerOut(BaseModel):
    id: int
    name: str
    email: EmailStr
    phone: str

    model_config = ConfigDict(from_attributes=True)


#Masszórök
class MasseurCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)


class MasseurOut(BaseModel):
    id: int
    name: str
    active: bool

    model_config = ConfigDict(from_attributes=True)


#Szolgáltatások
class ServiceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(max_length=500)
    duration: int = Field(ge=15, le=240)
    price: float = Field(gt=0)


class ServiceOut(BaseModel):
    id: int
    name: str
    description: str
    duration: int
    price: float
    active: bool

    model_config = ConfigDict(from_attributes=True)


#Foglalás
class AppointmentCreate(BaseModel):
    customer_id: int
    masseur_id: int
    service_id: int
    start_at: datetime


class AppointmentOut(BaseModel):
    id: int
    customer_id: int
    masseur_id: int
    service_id: int
    start_at: datetime
    status: str

    model_config = ConfigDict(from_attributes=True)