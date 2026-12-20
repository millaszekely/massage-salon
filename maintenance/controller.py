import logging
from pathlib import Path

from maintenance.provider import NeonProvider, RenderProvider
from maintenance.backup import BackupManager

from backend.database import DB_PATH

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import create_engine, text

import asyncio
import json

import os
from dotenv import load_dotenv, set_key

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

load_dotenv(ENV_FILE)


logger = logging.getLogger(__name__)


class MaintenanceController:
    """A Masszázs Salon adatbázis-karbantartási műveleteit vezérli."""

    def __init__(self):
        self.provider = NeonProvider()
        self.backup_manager = BackupManager()

    async def check_database_status(self) -> dict:
        """Ellenőrzi a Neon-projekt állapotát."""

        logger.info("Adatbázis állapotának ellenőrzése.")

        try:
            project_data = await self.provider.get_project_status()
            project = project_data.get("project", {})

            consumption_end = project.get("consumption_period_end")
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
                "maintenance_window": maintenance_window,
            }

            logger.info("Neon projekt: %s", result["project_name"])
            logger.info("Előfizetés: %s", result["subscription"])
            logger.info("Fogyasztási időszak vége: %s", consumption_end)
            logger.info("Karbantartási időablak: %s", maintenance_window)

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
            minutes=30,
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
            # 1. Biztonsági mentés készítése
            backup_path = self.backup_manager.create_postgres_backup()

            logger.info("Biztonsági mentés elkészült.")

            # 2. Meglévő új projekt ellenőrzése
            new_project_id = os.getenv(
                "NEON_REPLACEMENT_PROJECT_ID"
            )

            if not new_project_id:

                # Új projekt létrehozása
                result = await self.provider.create_replacement_project(
                    "luna-salon-replacement"
                )

                project = result.get("project", {})
                new_project_id = project.get("id")

                if not new_project_id:
                    raise RuntimeError(
                        "Az új projekt azonosítója nem érkezett meg."
                    )

                # Az azonosító mentése, hogy újrapróbálkozáskor
                # ne hozzunk létre még egy projektet.
                set_key(
                    str(ENV_FILE),
                    "NEON_REPLACEMENT_PROJECT_ID",
                    new_project_id,
                )

                logger.info("Új Neon-projekt létrehozva.")

            # 3. Kapcsolati adatok lekérése
            details = await self.retry_operation(
                lambda: self.provider.get_project_connection_details(
                    new_project_id
                )
            )

            new_database_url = details["uri"]
                        # Biztonsági ellenőrzés
            original_database_url = os.getenv("NEON_DIRECT_URL")

            if not original_database_url:
                raise ValueError(
                    "Hiányzik az eredeti adatbázis kapcsolati URL-je."
                )

            if new_project_id == os.getenv("NEON_PROJECT_ID"):
                raise ValueError(
                    "Az új projekt nem lehet az eredeti projekt."
                )

            if new_database_url == original_database_url:
                raise ValueError(
                    "A visszaállítás célja nem lehet az eredeti adatbázis."
                )

            if not new_database_url.startswith("postgresql://"):
                raise ValueError(
                    "Érvénytelen új adatbázis-kapcsolat."
                )

            # 4. Mentés visszaállítása az új adatbázisba
            await self.retry_operation(
                lambda: asyncio.to_thread(
                    self.backup_manager.restore_postgres_backup,
                    str(backup_path),
                    new_database_url,
                )
            )

            logger.info("Adatbázis visszaállítása sikeres.")

            # 5. Eredeti és új adatbázis ellenőrzése

            original_database_url = os.getenv("NEON_DIRECT_URL")

            if not original_database_url:
                raise ValueError(
                    "Hiányzik az eredeti adatbázis kapcsolati URL-je."
                )

            original_counts = self.get_table_counts(
                original_database_url
            )

            new_counts = self.get_table_counts(
                new_database_url
            )

            if original_counts != new_counts:
                raise RuntimeError(
                    "Az adatbázisok rekordszámai nem egyeznek! "
                    f"Eredeti: {original_counts}, "
                    f"Új: {new_counts}"
                )

            logger.info(
                "Az adatbázisok ellenőrzése sikeres: %s",
                new_counts
            )
            # 6. Kapcsolati URL mentése a konfigurációba
            set_key(
                str(ENV_FILE),
                "NEON_NEW_DATABASE_URL",
                new_database_url,
            )

            # 7. Render adatbáziskapcsolat frissítése
            render_provider = RenderProvider()

            try:
                await render_provider.update_database_url(new_database_url)

                logger.info(
                    "A Render DATABASE_URL sikeresen frissítve."
                )

            except Exception as error:
                logger.exception(
                    "A Render adatbáziskapcsolat frissítése sikertelen."
                )

                return {
                    "success": False,
                    "database_restored": True,
                    "render_updated": False,
                    "project_id": new_project_id,
                    "message": f"Az új adatbázis elkészült, de a Render frissítése sikertelen: {error}",
                }

            # 8. Új deploy indítása és ellenőrzése
            try:
                deploy_result = await render_provider.deploy_service()

                deploy_id = deploy_result.get("id")

                if not deploy_id:
                    raise RuntimeError(
                        "A Render API nem adott vissza deploy azonosítót."
                    )

                logger.info(
                    "Render deploy elindítva. Azonosító: %s",
                    deploy_id
                )

                deploy_success = await render_provider.wait_for_deploy(
                    deploy_id
                )

                if not deploy_success:
                    return {
                        "success": False,
                        "database_restored": True,
                        "render_updated": True,
                        "deploy_started": True,
                        "deploy_completed": False,
                        "project_id": new_project_id,
                        "message": "A deploy nem fejeződött be sikeresen."
                    }

                logger.info("A Render deploy sikeresen befejeződött.")

            except Exception as error:
                logger.exception("A Render deploy sikertelen.")

                return {
                    "success": False,
                    "database_restored": True,
                    "render_updated": True,
                    "deploy_started": False,
                    "project_id": new_project_id,
                    "message": f"Render deploy hiba: {error}"
                }

            # 9. Karbantartási kérés teljesítése
            self.complete_maintenance_request(request)

            return {
                "success": True,
                "project_id": new_project_id,
                "database": details["database_name"],
                "message": "Az adatbázis sikeresen lecserélve."
            }
        except Exception:
            logger.exception(
                "Az adatbázis-helyettesítési folyamat sikertelen."
            )
            raise