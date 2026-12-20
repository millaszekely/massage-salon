from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.database import Base, get_session, initialize_maintenance_state


# Tesztadatbázis 
def test_api_workflow():

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool
    )

    Base.metadata.create_all(bind=test_engine)
    initialize_maintenance_state(test_engine)

    def override_get_session():
        with Session(test_engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session

    try:
        client = TestClient(app)

        # Szolgáltatás
        service_response = client.post(
            "/services/",
            json={
                "name": "Svédmasszázs",
                "description": "Teljes testet ellazító masszázs.",
                "duration": 60,
                "price": 12000
            }
        )

        assert service_response.status_code == 201

        service_id = service_response.json()["id"]

        # Masszőr
        masseur_response = client.post(
            "/masseurs/",
            json={"name": "Teszt Anna"}
        )

        assert masseur_response.status_code == 201

        masseur_id = masseur_response.json()["id"]

        # Vendég
        customer_response = client.post(
            "/customers/",
            json={
                "name": "Teszt Elek",
                "email": "teszt@example.com",
                "phone": "+36301234567"
            }
        )

        assert customer_response.status_code == 201

        customer_id = customer_response.json()["id"]

        # Foglalás
        appointment_response = client.post(
            "/appointments/",
            json={
                "customer_id": customer_id,
                "masseur_id": masseur_id,
                "service_id": service_id,
                "start_at": "2027-01-10T10:00:00"
            }
        )

        assert appointment_response.status_code == 201
        assert appointment_response.json()["status"] == "booked"

        # Foglalások lekérdezése
        get_response = client.get("/appointments/")

        assert get_response.status_code == 200
        assert len(get_response.json()) == 1

    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()