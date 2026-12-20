import os
import shutil
import subprocess
import logging

from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


class BackupManager:
    """A Luna Salon adatbázisának biztonsági mentését kezeli."""

    def __init__(self, backup_directory: str = "backups"):
        self.backup_directory = Path(backup_directory)
        self.backup_directory.mkdir(
            parents=True,
            exist_ok=True
        )

    # --------------------------------------------------
    # SQLite adatbázis mentése
    # --------------------------------------------------

    def create_backup(self, database_path: str) -> Path:
        """Biztonsági másolatot készít az SQLite adatbázisról."""

        source = Path(database_path)

        if not source.exists():
            raise FileNotFoundError(
                f"Az adatbázis nem található: {source}"
            )

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        backup_name = f"massage_salon_backup_{timestamp}.db"
        destination = self.backup_directory / backup_name

        shutil.copy2(source, destination)

        logger.info("SQLite mentés elkészült: %s", destination)

        return destination

    # --------------------------------------------------
    # SQLite adatbázis visszaállítása
    # --------------------------------------------------

    def restore_backup(
        self,
        backup_path: str,
        destination_path: str
    ) -> Path:
        """Visszaállítja az SQLite adatbázist egy mentésből."""

        backup = Path(backup_path)
        destination = Path(destination_path)

        if not backup.exists():
            raise FileNotFoundError(
                f"A biztonsági mentés nem található: {backup}"
            )

        if backup.stat().st_size == 0:
            raise ValueError("A biztonsági mentés üres.")

        destination.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        shutil.copy2(backup, destination)

        logger.info("SQLite adatbázis visszaállítva.")

        return destination

    # --------------------------------------------------
    # PostgreSQL adatbázis mentése
    # --------------------------------------------------

    def create_postgres_backup(self) -> Path:
        """Biztonsági mentést készít a Neon PostgreSQL adatbázisról."""

        database_url = os.getenv("NEON_DIRECT_URL")

        if not database_url:
            raise ValueError(
                "Hiányzik a NEON_DIRECT_URL konfiguráció."
            )

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        backup_name = f"massage_salon_postgres_{timestamp}.dump"
        destination = self.backup_directory / backup_name

        pg_dump = shutil.which("pg_dump")

        if pg_dump is None:
            raise RuntimeError(
                "A pg_dump program nem található a PATH környezeti változóban."
            )

        command = [
            pg_dump,
            "--format=custom",
            "--no-owner",
            "--no-acl",
            "--file",
            str(destination),
            database_url,
        ]

        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )

            if not destination.exists() or destination.stat().st_size == 0:
                raise RuntimeError(
                    "A PostgreSQL mentés üres vagy nem jött létre."
                )

            logger.info(
                "PostgreSQL mentés elkészült: %s",
                destination
            )

            return destination

        except subprocess.CalledProcessError as error:
            destination.unlink(missing_ok=True)

            logger.error(
                "PostgreSQL mentési hiba: %s",
                error.stderr
            )

            raise RuntimeError(
                "Nem sikerült elkészíteni a PostgreSQL mentést."
            ) from error

        except Exception:
            destination.unlink(missing_ok=True)
            raise

    # --------------------------------------------------
    # PostgreSQL adatbázis visszaállítása
    # --------------------------------------------------

    def restore_postgres_backup(
        self,
        backup_path: str,
        target_database_url: str
    ) -> bool:
        """PostgreSQL adatbázis visszaállítása mentésből."""

        backup = Path(backup_path)

        if not backup.exists():
            raise FileNotFoundError(
                f"A mentés nem található: {backup}"
            )

        if backup.stat().st_size == 0:
            raise ValueError(
                "A biztonsági mentés üres."
            )

        if not target_database_url.startswith("postgresql://"):
            raise ValueError(
                "Érvénytelen PostgreSQL kapcsolati URL."
            )

        pg_restore = shutil.which("pg_restore")

        if pg_restore is None:
            raise RuntimeError(
                "A pg_restore program nem található a PATH környezeti változóban."
            )

        command = [
            pg_restore,
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-acl",
            "--exit-on-error",
            "--single-transaction",
            "--dbname",
            target_database_url,
            str(backup),
        ]

        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=600,
            )

            logger.info(
                "PostgreSQL adatbázis sikeresen visszaállítva."
            )

            return True

        except subprocess.CalledProcessError as error:
            logger.error(
                "PostgreSQL visszaállítási hiba: %s",
                error.stderr
            )

            raise RuntimeError(
                "Nem sikerült visszaállítani a PostgreSQL adatbázist."
            ) from error