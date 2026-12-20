from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.database import (
    Base,
    get_session,
    initialize_maintenance_state,
    set_maintenance_mode,
)
from backend.models import MaintenanceState

#Adatbázis
def setup_test_database():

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

    return test_engine


# Új szolgáltatás
def test_create_service():

    test_engine = setup_test_database()

    try:
        client = TestClient(app)

        response = client.post(
            "/services/",
            json={
                "name": "Svédmasszázs",
                "description": "Relaxáló teljes testmasszázs.",
                "duration": 60,
                "price": 12000
            }
        )

        assert response.status_code == 201
        assert response.json()["name"] == "Svédmasszázs"
        assert response.json()["duration"] == 60

    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


# Szolgáltatások lekérdezése
def test_get_services():

    test_engine = setup_test_database()

    try:
        client = TestClient(app)

        client.post(
            "/services/",
            json={
                "name": "Maderoterápia",
                "description": "Fás eszközökkel végzett kezelés.",
                "duration": 60,
                "price": 14000
            }
        )

        response = client.get("/services/")

        assert response.status_code == 200
        assert len(response.json()) == 1
        assert response.json()[0]["name"] == "Maderoterápia"

    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


# Érvénytelen szolgáltatás adatainak tesztelése
def test_create_service_invalid_data():

    test_engine = setup_test_database()

    try:
        client = TestClient(app)

        response = client.post(
            "/services/",
            json={
                "name": "A",
                "description": "Teszt",
                "duration": 5,
                "price": -1000
            }
        )

        assert response.status_code == 422

    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


def test_maintenance_mode_blocks_writes_but_allows_reads():
    test_engine = setup_test_database()

    try:
        with Session(test_engine) as session:
            assert session.get(MaintenanceState, 1).enabled is False

        set_maintenance_mode(test_engine, True)

        client = TestClient(app)
        write_response = client.post(
            "/services/",
            json={
                "name": "Tesztkezelés",
                "description": "Karbantartási mód teszt",
                "duration": 60,
                "price": 10000,
            },
        )
        read_response = client.get("/services/")

        assert write_response.status_code == 503
        assert "karbantartás alatt" in write_response.json()["detail"]
        assert read_response.status_code == 200
        assert read_response.json() == []
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()