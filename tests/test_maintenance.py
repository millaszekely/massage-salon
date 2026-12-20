import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from maintenance.provider import NeonProvider
from maintenance.backup import BackupManager
from maintenance.controller import MaintenanceController



@pytest.fixture
def provider():
    with patch.dict(
        "os.environ",
        {
            "NEON_API_KEY": "test-api-key",
            "NEON_PROJECT_ID": "test-project-id",
        },
    ):
        return NeonProvider()


@pytest.mark.asyncio
async def test_get_project_status(provider):

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "project": {
            "id": "test-project-id",
            "name": "Masszázs Salon"
        }
    }

    mock_response.raise_for_status.return_value = None

    with patch(
        "maintenance.provider.httpx.AsyncClient"
    ) as mock_client:

        mock_client.return_value.__aenter__.return_value.get = AsyncMock(
            return_value=mock_response
        )

        result = await provider.get_project_status()

    assert result["project"]["id"] == "test-project-id"
    assert result["project"]["name"] == "Masszázs Salon"



def test_create_backup(tmp_path):
    # Tesztadatbázis létrehozása
    database = tmp_path / "massage_salon.db"
    database.write_text("test database content")

    # Mentés elkészítése
    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    backup_path = manager.create_backup(str(database))

    # Ellenőrzések
    assert backup_path.exists()
    assert backup_path.read_text() == "test database content"


def test_backup_missing_database(tmp_path):
    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    missing_database = tmp_path / "missing.db"

    with pytest.raises(FileNotFoundError):
        manager.create_backup(str(missing_database))


def test_restore_backup(tmp_path):
    backup_file = tmp_path / "backup.db"
    backup_file.write_text("original database content")

    destination = tmp_path / "restored" / "massage_salon.db"

    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    restored_path = manager.restore_backup(
        str(backup_file),
        str(destination)
    )

    assert restored_path.exists()
    assert restored_path.read_text() == "original database content"


def test_restore_empty_backup(tmp_path):
    backup_file = tmp_path / "empty.db"
    backup_file.write_text("")

    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    with pytest.raises(ValueError):
        manager.restore_backup(
            str(backup_file),
            str(tmp_path / "restored.db")
        )

@pytest.mark.asyncio
async def test_controller_checks_database_status(monkeypatch):

    class MockProvider:
        async def get_project_status(self):
            return {
                "project": {
                    "id": "test-project",
                    "name": "Masszázs Salon"
                }
            }

    monkeypatch.setattr(
        "maintenance.controller.NeonProvider",
        MockProvider
    )

    controller = MaintenanceController()

    result = await controller.check_database_status()

    assert result["success"] is True
    assert result["project"]["project"]["name"] == "Masszázs Salon"

@pytest.mark.asyncio
async def test_provider_retries_after_temporary_error(provider):

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "project": {"id": "test-project-id"}
    }
    mock_response.raise_for_status.return_value = None

    with patch(
        "maintenance.provider.httpx.AsyncClient"
    ) as mock_client:

        mock_get = AsyncMock(
            side_effect=[
                __import__(
                    "httpx"
                ).ConnectError("Temporary connection error"),
                mock_response,
            ]
        )

        mock_client.return_value.__aenter__.return_value.get = mock_get

        with patch("maintenance.provider.asyncio.sleep", new_callable=AsyncMock):
            result = await provider.get_project_status()

    assert result["project"]["id"] == "test-project-id"
    assert mock_get.await_count == 2

def test_postgres_backup_missing_url(tmp_path, monkeypatch):
    monkeypatch.delenv("NEON_DIRECT_URL", raising=False)

    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    with pytest.raises(ValueError, match="NEON_DIRECT_URL"):
        manager.create_postgres_backup()

def test_postgres_restore_missing_backup(tmp_path):
    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    missing_backup = tmp_path / "missing.dump"

    with pytest.raises(FileNotFoundError):
        manager.restore_postgres_backup(
            str(missing_backup),
            "postgresql://test:test@localhost/test"
        )


def test_postgres_restore_empty_backup(tmp_path):
    backup_file = tmp_path / "empty.dump"
    backup_file.write_text("")

    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    with pytest.raises(ValueError, match="üres"):
        manager.restore_postgres_backup(
            str(backup_file),
            "postgresql://test:test@localhost/test"
        )


def test_postgres_restore_invalid_url(tmp_path):
    backup_file = tmp_path / "backup.dump"
    backup_file.write_text("test backup content")

    manager = BackupManager(
        backup_directory=str(tmp_path / "backups")
    )

    with pytest.raises(ValueError, match="Érvénytelen"):
        manager.restore_postgres_backup(
            str(backup_file),
            "invalid-database-url"
        )

def test_controller_restores_to_test_branch(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "NEON_API_KEY",
        "test-api-key"
    )
    monkeypatch.setenv(
        "NEON_PROJECT_ID",
        "test-project-id"
    )
    monkeypatch.setenv(
        "NEON_RESTORE_URL",
        "postgresql://test:test@localhost/restore"
    )
    monkeypatch.setenv(
        "NEON_DIRECT_URL",
        "postgresql://test:test@localhost/original"
    )
    

    controller = MaintenanceController()

    backup_file = tmp_path / "backup.dump"
    backup_file.write_text("test backup")

    with patch.object(
        controller.backup_manager,
        "restore_postgres_backup",
        return_value=True
    ) as mock_restore:

        result = controller.restore_postgres_backup(
            str(backup_file)
        )

    assert result is True

    mock_restore.assert_called_once_with(
        str(backup_file),
        "postgresql://test:test@localhost/restore"
    )