import logging
import tempfile
import uuid
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from maintenance.provider import NeonProvider, RenderProvider
from maintenance.backup import BackupManager

from backend.database import DB_PATH, set_maintenance_mode
from backend.models import Appointment, Customer, Masseur, Service
from backend.services.booking_service import intervals_overlap, normalize_datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import create_engine, text
from sqlalchemy import select
from sqlalchemy.orm import Session

import asyncio
import json

import os
from dotenv import load_dotenv, set_key
import httpx

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)


logger = logging.getLogger(__name__)

DATABASE_MODELS = {
    "customers": Customer,
    "masseurs": Masseur,
    "services": Service,
    "appointments": Appointment,
}


class MaintenanceController:
    """A Masszázs Salon adatbázis-karbantartási műveleteit vezérli."""

    def __init__(self):
        self.provider = NeonProvider()
        self.backup_manager = BackupManager()
        self.check_interval_minutes = self._positive_int_setting(
            "MAINTENANCE_INTERVAL_MINUTES",
            default=30,
        )
        self.expiry_warning_days = self._positive_int_setting(
            "MAINTENANCE_EXPIRY_WARNING_DAYS",
            default=7,
        )

    @staticmethod
    def _positive_int_setting(name: str, default: int) -> int:
        try:
            value = int(os.getenv(name, str(default)))
        except ValueError as error:
            raise ValueError(f"A {name} értéke egész szám legyen.") from error

        if value < 1:
            raise ValueError(f"A {name} értékének legalább 1-nek kell lennie.")

        return value

    @staticmethod
    def _parse_utc_datetime(value: str | None) -> datetime | None:
        if value is None:
            return None

        if not isinstance(value, str):
            raise ValueError("A Neon dátummezője nem szöveges érték.")

        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed.astimezone(timezone.utc)

    async def check_database_status(self) -> dict:
        """Ellenőrzi a Neon-projekt állapotát."""

        logger.info("Adatbázis állapotának ellenőrzése.")

        try:
            project_data = await self.provider.get_project_status()
            project = project_data.get("project", {})

            consumption_end = project.get("consumption_period_end")
            expires_at = self._parse_utc_datetime(project.get("expires_at"))
            expiry_warning = (
                expires_at is not None
                and expires_at
                <= datetime.now(timezone.utc)
                + timedelta(days=self.expiry_warning_days)
            )
            maintenance_window = project.get("settings", {}).get(
                "maintenance_window", {}
            )

            result = {
                "success": True,
                "project_id": project.get("id"),
                "project_name": project.get("name"),
                "subscription": project.get("owner", {}).get(
                    "subscription_type"
                ),
                "consumption_period_end": consumption_end,
                "expires_at": (
                    expires_at.isoformat() if expires_at is not None else None
                ),
                "expiry_warning": expiry_warning,
                "expiry_warning_days": self.expiry_warning_days,
                "maintenance_window": maintenance_window,
            }

            logger.info("Neon projekt: %s", result["project_name"])
            logger.info("Előfizetés: %s", result["subscription"])
            logger.info("Fogyasztási időszak vége: %s", consumption_end)
            logger.info("Karbantartási időablak: %s", maintenance_window)
            if expiry_warning:
                logger.warning(
                    "A Neon-projekt lejárt vagy %s napon belül lejár: %s",
                    self.expiry_warning_days,
                    expires_at.isoformat(),
                )

            return {
                **result,
                "project": project_data
            }

        except Exception:
            logger.exception("Nem sikerült lekérdezni az adatbázist.")

            return {
                "success": False,
                "project": None
            }
        
    def create_local_backup(self) -> Path:
        """Biztonsági mentést készít a helyi adatbázisról."""

        logger.info("Helyi adatbázismentés indítása.")

        backup_path = self.backup_manager.create_backup(
            str(DB_PATH)
        )

        logger.info("Mentés elkészült: %s", backup_path)

        return backup_path

    def restore_local_backup(
        self,
        backup_path: str
    ) -> Path:
        """Visszaállítja a helyi adatbázist egy mentésből."""

        logger.info("Adatbázis visszaállításának indítása.")

        restored_path = self.backup_manager.restore_backup(
            backup_path,
            str(DB_PATH)
        )

        logger.info("Adatbázis visszaállítva.")

        return restored_path

    def restore_postgres_backup(self, backup_path: str) -> bool:
        """PostgreSQL adatbázis visszaállítása a tesztbranchre."""

        target_database_url = os.getenv("NEON_RESTORE_URL")
        original_database_url = os.getenv("NEON_DIRECT_URL")

        if not target_database_url:
            raise ValueError(
                "Hiányzik a NEON_RESTORE_URL konfiguráció."
            )

        if not original_database_url:
            raise ValueError(
                "Hiányzik az eredeti adatbázis kapcsolati URL-je."
            )

        if target_database_url == original_database_url:
            raise ValueError(
                "A visszaállítás célja nem lehet az eredeti adatbázis."
            )

        if not target_database_url.startswith("postgresql://"):
            raise ValueError(
                "Érvénytelen tesztadatbázis-kapcsolat."
            )

        logger.info(
            "PostgreSQL visszaállítás indítása a tesztbranchre."
        )

        result = self.backup_manager.restore_postgres_backup(
            backup_path,
            target_database_url
        )

        logger.info("PostgreSQL visszaállítás sikeres.")

        return result
    def get_table_counts(self, database_url: str) -> dict:
        """Lekéri az adatbázis tábláinak rekordszámait."""

        engine = create_engine(database_url)

        tables = [
            "customers",
            "masseurs",
            "services",
            "appointments",
        ]

        counts = {}

        try:
            with engine.connect() as connection:
                for table in tables:
                    count = connection.execute(
                        text(f"SELECT COUNT(*) FROM {table}")
                    ).scalar_one()

                    counts[table] = count

        finally:
            engine.dispose()

        return counts

    @staticmethod
    def _record_value(value):
        if isinstance(value, datetime):
            return value.isoformat()
        return value

    @classmethod
    def _booking_rule_results(cls, tables: dict) -> list[dict]:
        services = {
            row["id"]: row["duration"]
            for row in tables["services"]
        }
        appointments = [
            row for row in tables["appointments"]
            if row["status"] == "booked"
        ]
        results = []

        for index, first in enumerate(appointments):
            first_start = normalize_datetime(
                datetime.fromisoformat(first["start_at"])
            )
            first_end = first_start + timedelta(
                minutes=services[first["service_id"]]
            )

            for second in appointments[index + 1:]:
                if second["masseur_id"] != first["masseur_id"]:
                    continue

                second_start = normalize_datetime(
                    datetime.fromisoformat(second["start_at"])
                )
                second_end = second_start + timedelta(
                    minutes=services[second["service_id"]]
                )
                results.append({
                    "appointment_ids": [first["id"], second["id"]],
                    "overlap": intervals_overlap(
                        first_start,
                        first_end,
                        second_start,
                        second_end,
                    ),
                })

        return results

    def get_database_snapshot(self, database_url: str) -> dict:
        """Reads complete application rows and their booking-rule outcomes."""

        snapshot = {}
        snapshot_engine = create_engine(database_url)
        try:
            with Session(snapshot_engine) as session:
                for table_name, model in DATABASE_MODELS.items():
                    columns = [column.key for column in model.__table__.columns]
                    rows = session.scalars(
                        select(model).order_by(model.id)
                    ).all()
                    snapshot[table_name] = [
                        {
                            column: self._record_value(getattr(row, column))
                            for column in columns
                        }
                        for row in rows
                    ]
        finally:
            snapshot_engine.dispose()

        customer_ids = {row["id"] for row in snapshot["customers"]}
        masseur_ids = {row["id"] for row in snapshot["masseurs"]}
        service_ids = {row["id"] for row in snapshot["services"]}

        for appointment in snapshot["appointments"]:
            if (
                appointment["customer_id"] not in customer_ids
                or appointment["masseur_id"] not in masseur_ids
                or appointment["service_id"] not in service_ids
            ):
                raise RuntimeError(
                    "Az adatbázisban hibás foglalási kapcsolat található."
                )

        snapshot["booking_rule"] = self._booking_rule_results(snapshot)
        return snapshot

    @staticmethod
    def _api_datetime(value: str) -> str:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed.isoformat()

    async def verify_deployed_backend(self, snapshot: dict) -> None:
        """Checks API data from the newly deployed backend against the restore."""

        backend_url = os.getenv("RENDER_BACKEND_URL")
        if not backend_url:
            raise ValueError("Hiányzik a RENDER_BACKEND_URL konfiguráció.")

        expected_fields = {
            "customers": ("id", "name", "email", "phone"),
            "masseurs": ("id", "name", "active"),
            "services": (
                "id", "name", "description", "duration", "price", "active"
            ),
            "appointments": (
                "id", "customer_id", "masseur_id", "service_id",
                "start_at", "status",
            ),
        }
        paths = {
            "customers": "/customers/",
            "masseurs": "/masseurs/",
            "services": "/services/",
            "appointments": "/appointments/",
        }

        async with httpx.AsyncClient(
            base_url=backend_url.rstrip("/"),
            timeout=20.0,
        ) as client:
            health = await client.get("/health")
            health.raise_for_status()
            if health.json().get("status") != "ok":
                raise RuntimeError("A telepített backend nem egészséges.")

            for table, path in paths.items():
                response = await client.get(path)
                response.raise_for_status()
                actual_rows = response.json()
                expected_rows = snapshot[table]

                if table == "masseurs":
                    expected_rows = [
                        row for row in expected_rows if row["active"]
                    ]
                elif table == "services":
                    expected_rows = [
                        row for row in expected_rows if row["active"]
                    ]

                expected = [
                    {
                        field: (
                            self._api_datetime(row[field])
                            if field == "start_at"
                            else row[field]
                        )
                        for field in expected_fields[table]
                    }
                    for row in expected_rows
                ]
                actual = [
                    {
                        field: (
                            self._api_datetime(row[field])
                            if field == "start_at"
                            else row[field]
                        )
                        for field in expected_fields[table]
                    }
                    for row in actual_rows
                ]
                expected.sort(key=lambda row: row["id"])
                actual.sort(key=lambda row: row["id"])

                if actual != expected:
                    raise RuntimeError(
                        "A telepített backend adatai eltérnek a visszaállított "
                        f"{table} adatoktól."
                    )

        logger.info(
            "A Render API tartalma ellenőrizve. Rekordszámok: %s",
            {table: len(snapshot[table]) for table in DATABASE_MODELS},
        )

    async def verify_backend_write_gate(self) -> None:
        """Refuses to pause writes until the guarded API release is deployed."""

        backend_url = os.getenv("RENDER_BACKEND_URL")
        if not backend_url:
            raise ValueError("Hiányzik a RENDER_BACKEND_URL konfiguráció.")

        async with httpx.AsyncClient(
            base_url=backend_url.rstrip("/"),
            timeout=15.0,
        ) as client:
            response = await client.get("/health")
            response.raise_for_status()
            health = response.json()

        if health.get("write_gate") != "database_row_lock_v1":
            raise RuntimeError(
                "A Render backend még nem tartalmazza a karbantartási "
                "írásvédelmet; előbb telepítsd az új API-verziót."
            )

    @staticmethod
    def verify_database_writable(database_url: str) -> None:
        """Performs a rolled-back application-table insert as a write probe."""

        probe_engine = create_engine(database_url)
        try:
            with Session(probe_engine) as session:
                probe = Customer(
                    name="Maintenance write probe",
                    email=f"maintenance-{uuid.uuid4()}@example.invalid",
                    phone="+0000000000",
                )
                session.add(probe)
                session.flush()
                if probe.id is None:
                    raise RuntimeError("A próbaírás nem kapott adatbázis-azonosítót.")
                session.rollback()
        finally:
            probe_engine.dispose()

    @staticmethod
    def synchronize_postgres_sequences(database_url: str) -> None:
        """Aligns restored PostgreSQL ID sequences with their table contents."""

        tables = (
            "maintenance_state",
            "customers",
            "masseurs",
            "services",
            "appointments",
        )
        sequence_engine = create_engine(database_url)
        try:
            with sequence_engine.begin() as connection:
                for table in tables:
                    connection.execute(
                        text(
                            f"""
                            SELECT setval(
                                pg_get_serial_sequence('{table}', 'id'),
                                COALESCE((SELECT MAX(id) FROM {table}), 1),
                                EXISTS(SELECT 1 FROM {table})
                            )
                            """
                        )
                    ).scalar_one()
        finally:
            sequence_engine.dispose()

    @staticmethod
    def run_state_path() -> Path:
        return BASE_DIR / "maintenance" / "run_state.json"

    def load_run_state(self, request_id: str) -> dict | None:
        path = self.run_state_path()
        if not path.exists():
            return None

        with path.open("r", encoding="utf-8") as file:
            state = json.load(file)

        if state.get("request_id") != request_id:
            if state.get("phase") != "completed":
                raise RuntimeError(
                    "Egy másik karbantartási futás nincs lezárva."
                )
            return None

        return state

    def save_run_state(self, state: dict, **updates) -> dict:
        state.update(updates)
        path = self.run_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)

        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=path.parent,
            delete=False,
        ) as file:
            json.dump(state, file, indent=2, ensure_ascii=False)
            temporary_path = Path(file.name)

        temporary_path.replace(path)
        return state

    @staticmethod
    def _phase_reached(state: dict, phase: str) -> bool:
        phases = (
            "requested",
            "writes_paused",
            "backup_created",
            "project_created",
            "restored",
            "verified",
            "backend_updated",
            "deployed",
            "backend_verified",
            "write_probe_passed",
            "completed",
        )
        return phases.index(state["phase"]) >= phases.index(phase)

    async def retry_operation(
        self,
        operation,
        max_attempts: int = 3,
    ):
        """Hibás művelet újrapróbálása exponenciális várakozással."""

        for attempt in range(1, max_attempts + 1):
            try:
                return await operation()

            except Exception:
                logger.exception(
                    "Művelet sikertelen. Próbálkozás: %s/%s",
                    attempt,
                    max_attempts,
                )

                if attempt == max_attempts:
                    raise

                await asyncio.sleep(2 ** attempt)

    def start_scheduler(self):
        """Elindítja az időzített adatbázis-ellenőrzést."""

        self.scheduler = AsyncIOScheduler()

        self.scheduler.add_job(
            self.check_database_status,
            trigger="interval",
            minutes=self.check_interval_minutes,
            id="database_status_check",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

        self.scheduler.start()

        logger.info("Az időzített karbantartás elindult.")
    def stop_scheduler(self):
        """Leállítja az időzített ellenőrzést."""

        if hasattr(self, "scheduler") and self.scheduler.running:
            self.scheduler.shutdown(wait=False)

            logger.info("Az időzített karbantartás leállt.")

    def load_maintenance_request(self) -> dict:
        """Betölti a karbantartási kérelmet."""

        state_file = BASE_DIR / "maintenance" / "maintenance_state.json"

        if not state_file.exists():
            raise FileNotFoundError(
                "Nem található a karbantartási kérés."
            )

        with open(state_file, "r", encoding="utf-8") as file:
            return json.load(file)


    def complete_maintenance_request(self, request: dict) -> None:
        """Sikeres adatbáziscsere után teljesítettnek jelöli a kérést."""

        state_file = BASE_DIR / "maintenance" / "maintenance_state.json"

        request["completed"] = True

        with open(state_file, "w", encoding="utf-8") as file:
            json.dump(request, file, indent=4, ensure_ascii=False)

        logger.info(
            "Karbantartási kérés teljesítve: %s",
            request["request_id"]
        )

    def activate_project_configuration(
        self,
        project_id: str,
        database_url: str,
    ) -> None:
        """Points future maintenance runs at the active Neon project."""

        set_key(str(ENV_FILE), "NEON_PROJECT_ID", project_id)
        set_key(str(ENV_FILE), "NEON_DIRECT_URL", database_url)
        os.environ["NEON_PROJECT_ID"] = project_id
        os.environ["NEON_DIRECT_URL"] = database_url


    async def replace_database(self) -> dict:
        """
        Új Neon-projekt létrehozása és az adatbázis
        visszaállítása az új projektbe.
        """

        logger.info("Adatbázis-helyettesítési folyamat indítása.")

        try:
            # 0. Karbantartási kérés ellenőrzése
            request = self.load_maintenance_request()

            if not request.get("authorized"):
                logger.warning("A karbantartási kérés nincs engedélyezve.")
                return {
                    "success": False,
                    "message": "A karbantartási kérés nincs engedélyezve."
                }

            if request.get("completed"):
                run = self.load_run_state(request["request_id"])
                if (
                    run is not None
                    and run.get("phase") == "completed"
                    and run.get("active_project_id")
                ):
                    if run.get("source_project_id") != request.get(
                        "target_project_id"
                    ):
                        raise RuntimeError(
                            "A befejezett karbantartási futás forrása eltér "
                            "a kérelemtől."
                        )
                    details = await self.provider.get_project_connection_details(
                        run["active_project_id"]
                    )
                    self.activate_project_configuration(
                        run["active_project_id"],
                        details["uri"],
                    )
                    return {
                        "success": True,
                        "project_id": run["active_project_id"],
                        "message": "A befejezett csere aktív Neon-beállításai frissítve.",
                    }
                logger.info("A karbantartási kérés már teljesítve lett.")
                return {
                    "success": False,
                    "message": "Ez a karbantartási kérés már teljesítve lett."
                }

            if request.get("target_project_id") != os.getenv("NEON_PROJECT_ID"):
                raise ValueError(
                    "A karbantartási kérés nem az aktuális Neon-projektre vonatkozik."
                )

            logger.info(
                "Engedélyezett karbantartási kérés: %s",
                request["request_id"]
            )
            source_database_url = os.getenv("NEON_DIRECT_URL")
            source_project_id = os.getenv("NEON_PROJECT_ID")
            if not source_database_url or not source_project_id:
                raise ValueError(
                    "Hiányzik a forrás Neon projekt vagy adatbázis URL."
                )

            run = self.load_run_state(request["request_id"])
            if run is None:
                run = {
                    "request_id": request["request_id"],
                    "source_project_id": source_project_id,
                    "phase": "requested",
                    "started_at": datetime.now(timezone.utc).isoformat(),
                }
                self.save_run_state(run)
            elif run.get("source_project_id") != source_project_id:
                raise RuntimeError(
                    "A mentett karbantartási futás forrása eltér az aktuális projekttől."
                )

            if run["phase"] == "completed":
                if not request.get("completed"):
                    request["active_project_id"] = run.get("active_project_id")
                    self.complete_maintenance_request(request)
                active_project_id = run.get("active_project_id")
                if not active_project_id:
                    raise RuntimeError(
                        "A befejezett futásból hiányzik az aktív Neon-projekt."
                    )
                details = await self.provider.get_project_connection_details(
                    active_project_id
                )
                self.activate_project_configuration(
                    active_project_id,
                    details["uri"],
                )
                return {
                    "success": True,
                    "project_id": active_project_id,
                    "message": "Ez a karbantartási futás már sikeresen befejeződött.",
                }

            if not self._phase_reached(run, "writes_paused"):
                await self.verify_backend_write_gate()
                set_maintenance_mode(source_database_url, True)
                self.save_run_state(run, phase="writes_paused")
                logger.info("Az adatbázis-írások karbantartási zárral letiltva.")

            backup_path = Path(run["backup_path"]) if run.get("backup_path") else None
            if backup_path is None or not backup_path.is_file():
                if self._phase_reached(run, "backup_created"):
                    raise FileNotFoundError(
                        "A korábban nyilvántartott végső mentés nem található; "
                        "a karbantartás aktív marad."
                    )
                backup_path = await asyncio.to_thread(
                    self.backup_manager.create_postgres_backup
                )
                self.save_run_state(
                    run,
                    phase="backup_created",
                    backup_path=str(backup_path.resolve()),
                )
            logger.info("Végső biztonsági mentés: %s", backup_path)

            replacement_name = run.get("replacement_name")
            if not replacement_name:
                request_slug = re.sub(
                    r"[^a-z0-9-]+",
                    "-",
                    request["request_id"].lower(),
                ).strip("-")
                replacement_name = f"massage-salon-replacement-{request_slug}"
                self.save_run_state(run, replacement_name=replacement_name)

            new_project_id = run.get("replacement_project_id")
            if not new_project_id and run.get("creation_started"):
                matches = await self.provider.find_projects_by_name(
                    replacement_name
                )
                if len(matches) != 1:
                    raise RuntimeError(
                        "A félbeszakadt Neon-projektlétrehozás állapota "
                        "nem egyértelmű; nem indul újabb létrehozás."
                    )
                new_project_id = matches[0].get("id")
                if not new_project_id:
                    raise RuntimeError(
                        "A Neon-projekt egyeztetése nem adott projektazonosítót."
                    )
                self.save_run_state(
                    run,
                    phase="project_created",
                    replacement_project_id=new_project_id,
                )

            if not new_project_id:
                self.save_run_state(run, creation_started=True)
                result = await self.provider.create_replacement_project(
                    replacement_name
                )
                new_project_id = result.get("project", {}).get("id")
                if not new_project_id:
                    raise RuntimeError(
                        "Az új Neon-projekt azonosítója nem érkezett meg."
                    )
                self.save_run_state(
                    run,
                    phase="project_created",
                    replacement_project_id=new_project_id,
                )
                set_key(
                    str(ENV_FILE),
                    "NEON_REPLACEMENT_PROJECT_ID",
                    new_project_id,
                )

            if new_project_id == source_project_id:
                raise ValueError("Az új projekt nem lehet a forrásprojekt.")

            details = await self.retry_operation(
                lambda: self.provider.get_project_connection_details(
                    new_project_id
                )
            )
            new_database_url = details["uri"]
            if (
                not new_database_url.startswith("postgresql://")
                or new_database_url == source_database_url
            ):
                raise ValueError("Érvénytelen vagy azonos céladatbázis-kapcsolat.")

            source_snapshot = self.get_database_snapshot(source_database_url)
            if not self._phase_reached(run, "restored"):
                await self.retry_operation(
                    lambda: asyncio.to_thread(
                        self.backup_manager.restore_postgres_backup,
                        str(backup_path),
                        new_database_url,
                    )
                )
                self.save_run_state(run, phase="restored")

            self.synchronize_postgres_sequences(new_database_url)
            target_snapshot = self.get_database_snapshot(new_database_url)
            if source_snapshot != target_snapshot:
                raise RuntimeError(
                    "A visszaállított adatok, kapcsolatok vagy foglalási "
                    "szabály eredménye eltér a forrásadatbázistól."
                )
            self.save_run_state(run, phase="verified")
            logger.info(
                "A teljes adattartalom és a foglalási szabály ellenőrizve."
            )

            render_provider = RenderProvider()
            render_updated = False
            deploy_started = False
            try:
                await render_provider.update_database_url(new_database_url)
                render_updated = True
                self.save_run_state(run, phase="backend_updated")
                deploy_result = await render_provider.deploy_service()
                deploy_started = True
                deploy_id = deploy_result.get("id")
                if not deploy_id:
                    raise RuntimeError(
                        "A Render API nem adott vissza deploy azonosítót."
                    )
                self.save_run_state(run, phase="backend_updated", deploy_id=deploy_id)
                if not await render_provider.wait_for_deploy(deploy_id):
                    return {
                        "success": False,
                        "database_restored": True,
                        "render_updated": True,
                        "deploy_completed": False,
                        "project_id": new_project_id,
                        "message": "A deploy sikertelen; a karbantartási zár aktív maradt.",
                    }
                self.save_run_state(run, phase="deployed")
            except Exception as error:
                logger.exception("Render átállás sikertelen; az írási zár aktív marad.")
                return {
                    "success": False,
                    "database_restored": True,
                    "render_updated": render_updated,
                    "deploy_started": deploy_started,
                    "project_id": new_project_id,
                    "message": f"Render átállási hiba: {error}",
                }

            await self.verify_deployed_backend(target_snapshot)
            self.save_run_state(run, phase="backend_verified")
            self.verify_database_writable(new_database_url)
            self.save_run_state(
                run,
                phase="write_probe_passed",
                active_project_id=new_project_id,
            )

            set_maintenance_mode(new_database_url, False)
            self.save_run_state(run, phase="completed")
            request["active_project_id"] = new_project_id
            self.complete_maintenance_request(request)
            self.activate_project_configuration(
                new_project_id,
                new_database_url,
            )

            return {
                "success": True,
                "project_id": new_project_id,
                "database": details["database_name"],
                "message": "Az adatbáziscsere és minden utóellenőrzés sikeres.",
            }
        except Exception:
            logger.exception(
                "Az adatbázis-helyettesítési folyamat sikertelen."
            )
            raise