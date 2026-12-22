import pytest
import asyncio
import json
import os
from unittest.mock import AsyncMock, MagicMock, call, patch
from datetime import datetime, timedelta, timezone

from maintenance.provider import NeonProvider
from maintenance.backup import BackupManager
from maintenance.controller import ENV_FILE, MaintenanceController
from backend.database import Base
from backend.models import Appointment, Customer, Masseur, Service
from sqlalchemy import create_engine
from sqlalchemy.orm import Session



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
async def test_controller_warns_when_project_expiry_is_within_configured_window(
    monkeypatch,
):
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=3)
    ).astimezone(timezone(timedelta(hours=2)))

    class MockProvider:
        async def get_project_status(self):
            return {
                "project": {
                    "id": "test-project",
                    "expires_at": expires_at.isoformat(),
                }
            }

    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    monkeypatch.setenv("MAINTENANCE_EXPIRY_WARNING_DAYS", "7")
    monkeypatch.setattr("maintenance.controller.NeonProvider", MockProvider)

    result = await MaintenanceController().check_database_status()

    assert result["success"] is True
    assert result["expiry_warning"] is True
    assert result["expires_at"].endswith("+00:00")


@pytest.mark.asyncio
async def test_consumption_period_end_is_not_treated_as_project_expiry(
    monkeypatch,
):
    consumption_period_end = (
        datetime.now(timezone.utc) + timedelta(days=2)
    ).isoformat()

    class MockProvider:
        async def get_project_status(self):
            return {
                "project": {
                    "id": "test-project",
                    "consumption_period_end": consumption_period_end,
                }
            }

    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    monkeypatch.setattr("maintenance.controller.NeonProvider", MockProvider)

    result = await MaintenanceController().check_database_status()

    assert result["success"] is True
    assert result["consumption_period_end"] == consumption_period_end
    assert result["expires_at"] is None
    assert result["expiry_warning"] is False


def test_scheduler_uses_configured_interval(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    monkeypatch.setenv("MAINTENANCE_INTERVAL_MINUTES", "17")
    monkeypatch.setattr(
        "maintenance.controller.NeonProvider",
        lambda: MagicMock(),
    )
    scheduler = MagicMock()
    monkeypatch.setattr(
        "maintenance.controller.AsyncIOScheduler",
        lambda: scheduler,
    )

    controller = MaintenanceController()
    controller.start_scheduler()

    assert scheduler.add_job.call_args.kwargs["minutes"] == 17
    assert (
        scheduler.add_job.call_args.args[0].__name__
        == "run_maintenance_cycle"
    )
    assert scheduler.add_job.call_args.kwargs["next_run_time"] is not None


@pytest.mark.asyncio
async def test_maintenance_cycle_skips_when_request_file_is_missing(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    controller = MaintenanceController()
    controller.check_database_status = AsyncMock(
        return_value={"success": True}
    )
    controller.load_maintenance_request = MagicMock(
        side_effect=FileNotFoundError
    )
    controller.replace_database = AsyncMock()

    result = await controller.run_maintenance_cycle()

    assert result == {"success": True}
    controller.replace_database.assert_not_awaited()


@pytest.mark.asyncio
async def test_maintenance_cycle_processes_authorized_pending_request(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    controller = MaintenanceController()
    controller.check_database_status = AsyncMock(
        return_value={"success": True}
    )
    controller.load_maintenance_request = MagicMock(
        return_value={
            "request_id": "TEST-MAINT-PENDING",
            "authorized": True,
            "completed": False,
        }
    )
    controller.replace_database = AsyncMock(
        return_value={"success": True, "message": "Csere kész."}
    )

    result = await controller.run_maintenance_cycle()

    assert result == {"success": True, "message": "Csere kész."}
    controller.check_database_status.assert_awaited_once()
    controller.replace_database.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "maintenance_request",
    [
        {"authorized": False, "completed": False},
        {"authorized": True, "completed": True},
    ],
)
async def test_maintenance_cycle_skips_unauthorized_or_completed_request(
    monkeypatch, maintenance_request
):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    controller = MaintenanceController()
    controller.check_database_status = AsyncMock(
        return_value={"success": True}
    )
    controller.load_maintenance_request = MagicMock(
        return_value=maintenance_request
    )
    controller.replace_database = AsyncMock()

    result = await controller.run_maintenance_cycle()

    assert result == {"success": True}
    controller.replace_database.assert_not_awaited()


@pytest.mark.asyncio
async def test_maintenance_cycle_skips_request_after_status_failure(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    controller = MaintenanceController()
    controller.check_database_status = AsyncMock(
        return_value={"success": False}
    )
    controller.load_maintenance_request = MagicMock()
    controller.replace_database = AsyncMock()

    result = await controller.run_maintenance_cycle()

    assert result == {"success": False}
    controller.load_maintenance_request.assert_not_called()
    controller.replace_database.assert_not_awaited()


def test_scheduler_rejects_non_positive_interval(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    monkeypatch.setenv("MAINTENANCE_INTERVAL_MINUTES", "0")
    monkeypatch.setattr(
        "maintenance.controller.NeonProvider",
        lambda: MagicMock(),
    )

    with pytest.raises(ValueError, match="legalább 1"):
        MaintenanceController()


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


@pytest.mark.asyncio
async def test_create_replacement_project_sets_explicit_database_configuration(
    provider,
    monkeypatch,
):
    monkeypatch.setenv("NEON_ORGANIZATION_ID", "test-organization")
    monkeypatch.setenv("NEON_COMPUTE_MIN_CU", "0.25")
    monkeypatch.setenv("NEON_COMPUTE_MAX_CU", "1")
    provider.get_project_status = AsyncMock(
        return_value={
            "project": {
                "region_id": "aws-eu-central-1",
                "pg_version": 16,
            }
        }
    )
    response = MagicMock()
    response.json.return_value = {"project": {"id": "replacement-project"}}
    response.raise_for_status.return_value = None
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.post = AsyncMock(return_value=response)

    with patch(
        "maintenance.provider.httpx.AsyncClient",
        return_value=client,
    ):
        result = await provider.create_replacement_project("test-replacement")

    assert result["project"]["id"] == "replacement-project"
    payload = client.post.await_args.kwargs["json"]["project"]
    assert payload["region_id"] == "aws-eu-central-1"
    assert payload["pg_version"] == 16
    assert payload["provisioner"] == "k8s-neonvm"
    assert payload["default_endpoint_settings"] == {
        "autoscaling_limit_min_cu": 0.25,
        "autoscaling_limit_max_cu": 1.0,
    }


@pytest.mark.asyncio
async def test_create_replacement_project_rejects_missing_postgres_version(
    provider,
    monkeypatch,
):
    monkeypatch.setenv("NEON_ORGANIZATION_ID", "test-organization")
    provider.get_project_status = AsyncMock(
        return_value={"project": {"region_id": "aws-eu-central-1"}}
    )

    with pytest.raises(ValueError, match="verziója nem ismert"):
        await provider.create_replacement_project("test-replacement")


@pytest.mark.asyncio
async def test_list_projects_uses_pagination(provider, monkeypatch):
    monkeypatch.setenv("NEON_ORGANIZATION_ID", "test-organization")
    responses = []
    for payload in (
        {
            "projects": [{"id": "project-1"}],
            "pagination": {"cursor": "page-2"},
        },
        {"projects": [{"id": "project-2"}], "pagination": {}},
    ):
        response = MagicMock()
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        responses.append(response)

    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(side_effect=responses)

    with patch(
        "maintenance.provider.httpx.AsyncClient",
        return_value=client,
    ):
        projects = await provider.list_projects()

    assert [project["id"] for project in projects] == [
        "project-1",
        "project-2",
    ]
    assert client.get.await_args_list[1].kwargs["params"]["cursor"] == "page-2"


@pytest.mark.asyncio
async def test_list_projects_rejects_incomplete_api_result(provider, monkeypatch):
    monkeypatch.setenv("NEON_ORGANIZATION_ID", "test-organization")
    response = MagicMock()
    response.json.return_value = {
        "projects": [{"id": "project-1"}],
        "unavailable": [{"id": "project-2"}],
    }
    response.raise_for_status.return_value = None
    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(return_value=response)

    with patch(
        "maintenance.provider.httpx.AsyncClient",
        return_value=client,
    ):
        with pytest.raises(RuntimeError, match="teljes projektlistát"):
            await provider.list_projects()


def test_project_quota_requires_effective_account_limit(monkeypatch):
    monkeypatch.delenv("NEON_MAX_PROJECTS", raising=False)

    with pytest.raises(ValueError, match="NEON_MAX_PROJECTS"):
        MaintenanceController._configured_project_limit()


@pytest.mark.asyncio
async def test_project_quota_blocks_when_no_project_slot_is_available(
    monkeypatch,
):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    monkeypatch.setenv("NEON_MAX_PROJECTS", "2")
    controller = MaintenanceController()
    controller.provider.list_projects = AsyncMock(
        return_value=[{"id": "project-1"}, {"id": "project-2"}]
    )

    with pytest.raises(RuntimeError, match="kvóta"):
        await controller.check_neon_project_quota()


def test_backup_storage_check_requires_conservative_free_space(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    controller = MaintenanceController()
    controller.backup_manager.backup_directory = tmp_path / "backups"

    connection = MagicMock()
    connection.execute.return_value.scalar_one.return_value = 1024
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value = connection
    monkeypatch.setattr("maintenance.controller.create_engine", lambda _: engine)
    monkeypatch.setattr(
        "maintenance.controller.shutil.disk_usage",
        lambda _: MagicMock(free=129 * 1024 * 1024),
    )

    controller.check_backup_storage("postgresql://test:test@localhost/source")

    engine.dispose.assert_called_once()
    connection.execute.assert_called_once()


def test_backup_storage_check_fails_before_backup_if_space_is_low(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    controller = MaintenanceController()
    controller.backup_manager.backup_directory = tmp_path / "backups"

    connection = MagicMock()
    connection.execute.return_value.scalar_one.return_value = 1024
    engine = MagicMock()
    engine.connect.return_value.__enter__.return_value = connection
    monkeypatch.setattr("maintenance.controller.create_engine", lambda _: engine)
    monkeypatch.setattr(
        "maintenance.controller.shutil.disk_usage",
        lambda _: MagicMock(free=1),
    )

    with pytest.raises(OSError, match="Nincs elegendő szabad tárhely"):
        controller.check_backup_storage(
            "postgresql://test:test@localhost/source"
        )

    engine.dispose.assert_called_once()


def test_replacement_audit_log_contains_only_allowlisted_fields(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    controller = MaintenanceController()
    audit_path = tmp_path / "logs" / "replacement.jsonl"
    monkeypatch.setattr(
        controller,
        "audit_log_path",
        lambda: audit_path,
    )

    controller.record_replacement_event(
        "postgresql://secret:password@example.invalid/db",
        "phase",
        phase="verified",
    )

    entry = json.loads(audit_path.read_text(encoding="utf-8"))
    assert entry["event"] == "phase"
    assert entry["phase"] == "verified"
    assert len(entry["request_id"]) == 16
    assert "secret" not in audit_path.read_text(encoding="utf-8")
    assert "password" not in audit_path.read_text(encoding="utf-8")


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

def prepare_replace_database_test(monkeypatch, tmp_path, render_mock):
    """A replace_database teszteléséhez szükséges környezet."""

    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "original-project")
    monkeypatch.setenv("NEON_REPLACEMENT_PROJECT_ID", "replacement-project")
    monkeypatch.setenv(
        "NEON_DIRECT_URL",
        "postgresql://test:test@localhost/original"
    )

    controller = MaintenanceController()
    controller.load_maintenance_request = MagicMock(
        return_value={
            "request_id": "TEST-MAINT-001",
            "target_project_id": "original-project",
            "authorized": True,
            "completed": False
        }
    )

    controller.complete_maintenance_request = MagicMock()
    monkeypatch.setattr(
        controller,
        "audit_log_path",
        lambda: tmp_path / "logs" / "replacement.jsonl",
    )

    backup_file = tmp_path / "backup.dump"
    backup_file.write_text("test backup")
    run_state = {
        "request_id": "TEST-MAINT-001",
        "source_project_id": "original-project",
        "phase": "project_created",
        "replacement_project_id": "replacement-project",
        "replacement_name": "massage-salon-replacement-test-maint-001",
        "backup_path": str(backup_file),
    }
    controller.load_run_state = MagicMock(return_value=run_state)
    controller.save_run_state = MagicMock(
        side_effect=lambda state, **updates: state.update(updates) or state
    )

    controller.backup_manager.create_postgres_backup = MagicMock(
        return_value=backup_file
    )

    controller.backup_manager.restore_postgres_backup = MagicMock(
        return_value=True
    )

    controller.provider.get_project_connection_details = AsyncMock(
        return_value={
            "uri": "postgresql://test:test@localhost/replacement",
            "database_name": "neondb"
        }
    )

    controller.get_table_counts = MagicMock(
        return_value={"customers": 2, "appointments": 3}
    )
    controller.get_database_snapshot = MagicMock(
        return_value={
            "customers": [],
            "masseurs": [],
            "services": [],
            "appointments": [],
            "booking_rule": [],
        }
    )
    controller.synchronize_postgres_sequences = MagicMock()
    controller.verify_deployed_backend = AsyncMock()
    controller.verify_backend_write_gate = AsyncMock()
    controller.verify_database_writable = MagicMock()

    async def retry_once(operation):
        return await operation()

    controller.retry_operation = retry_once

    monkeypatch.setattr(
        "maintenance.controller.RenderProvider",
        lambda: render_mock
    )

    monkeypatch.setattr(
        "maintenance.controller.set_key",
        MagicMock()
    )
    monkeypatch.setattr(
        "maintenance.controller.set_maintenance_mode",
        MagicMock(),
    )

    return controller


@pytest.mark.asyncio
async def test_verify_deployed_backend_accepts_matching_api_data(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    monkeypatch.setenv(
        "RENDER_BACKEND_URL",
        "https://massage-salon.example",
    )
    response_payloads = [
        {"status": "ok"},
        [],
        [],
        [],
        [],
    ]
    mock_responses = []
    for payload in response_payloads:
        response = MagicMock()
        response.json.return_value = payload
        response.raise_for_status.return_value = None
        mock_responses.append(response)

    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(side_effect=mock_responses)
    controller = MaintenanceController()
    snapshot = {
        "customers": [],
        "masseurs": [],
        "services": [],
        "appointments": [],
    }

    with patch(
        "maintenance.controller.httpx.AsyncClient",
        return_value=client,
    ):
        await controller.verify_deployed_backend(snapshot)

    assert client.get.await_count == 5


@pytest.mark.asyncio
async def test_verify_deployed_backend_rejects_mismatched_api_data(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    monkeypatch.setenv(
        "RENDER_BACKEND_URL",
        "https://massage-salon.example",
    )
    health_response = MagicMock()
    health_response.json.return_value = {"status": "ok"}
    health_response.raise_for_status.return_value = None
    customers_response = MagicMock()
    customers_response.json.return_value = []
    customers_response.raise_for_status.return_value = None

    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(
        side_effect=[health_response, customers_response]
    )
    controller = MaintenanceController()
    snapshot = {
        "customers": [{
            "id": 1,
            "name": "Test Customer",
            "email": "customer@example.invalid",
            "phone": "+3612345678",
        }],
        "masseurs": [],
        "services": [],
        "appointments": [],
    }

    with patch(
        "maintenance.controller.httpx.AsyncClient",
        return_value=client,
    ):
        with pytest.raises(RuntimeError, match="customers adatoktól"):
            await controller.verify_deployed_backend(snapshot)


@pytest.mark.asyncio
async def test_replace_database_render_update_failure(
    monkeypatch, tmp_path
):
    render_mock = MagicMock()

    render_mock.update_database_url = AsyncMock(
        side_effect=RuntimeError("Render API error")
    )

    render_mock.deploy_service = AsyncMock()
    render_mock.wait_for_deploy = AsyncMock(return_value=True)

    controller = prepare_replace_database_test(
        monkeypatch, tmp_path, render_mock
    )

    result = await controller.replace_database()

    assert result["success"] is False
    assert result["database_restored"] is True
    assert result["render_updated"] is False

    render_mock.update_database_url.assert_awaited_once()
    render_mock.deploy_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_replace_database_deploy_failure(
    monkeypatch, tmp_path
):
    render_mock = MagicMock()

    render_mock.update_database_url = AsyncMock(
        return_value={"success": True}
    )

    render_mock.deploy_service = AsyncMock(
        side_effect=RuntimeError("Deploy error")
    )
    render_mock.wait_for_deploy = AsyncMock(return_value=True)

    controller = prepare_replace_database_test(
        monkeypatch, tmp_path, render_mock
    )

    result = await controller.replace_database()

    assert result["success"] is False
    assert result["database_restored"] is True
    assert result["render_updated"] is True
    assert result["deploy_started"] is False

    render_mock.update_database_url.assert_awaited_once()
    render_mock.deploy_service.assert_awaited_once()


@pytest.mark.asyncio
async def test_replace_database_verifies_data_and_unlocks_only_after_probe(
    monkeypatch, tmp_path
):
    render_mock = MagicMock()
    render_mock.update_database_url = AsyncMock(return_value={"success": True})
    render_mock.deploy_service = AsyncMock(return_value={"id": "deploy-123"})
    render_mock.wait_for_deploy = AsyncMock(return_value=True)
    controller = prepare_replace_database_test(
        monkeypatch, tmp_path, render_mock
    )
    run_state = controller.load_run_state.return_value
    run_state["phase"] = "requested"
    maintenance_mode = MagicMock()
    set_key_mock = MagicMock()
    monkeypatch.setattr(
        "maintenance.controller.set_maintenance_mode",
        maintenance_mode,
    )
    monkeypatch.setattr("maintenance.controller.set_key", set_key_mock)

    result = await controller.replace_database()

    assert result["success"] is True
    assert set_key_mock.call_args_list[-2:] == [
        call(str(ENV_FILE), "NEON_PROJECT_ID", "replacement-project"),
        call(
            str(ENV_FILE),
            "NEON_DIRECT_URL",
            "postgresql://test:test@localhost/replacement",
        ),
    ]
    controller.verify_backend_write_gate.assert_awaited_once()
    controller.synchronize_postgres_sequences.assert_called_once_with(
        "postgresql://test:test@localhost/replacement"
    )
    controller.verify_deployed_backend.assert_awaited_once()
    controller.verify_database_writable.assert_called_once_with(
        "postgresql://test:test@localhost/replacement"
    )
    maintenance_mode.assert_any_call(
        "postgresql://test:test@localhost/original",
        True,
    )
    maintenance_mode.assert_any_call(
        "postgresql://test:test@localhost/replacement",
        False,
    )
    controller.complete_maintenance_request.assert_called_once()


@pytest.mark.asyncio
async def test_quota_preflight_stops_before_disabling_source_writes(
    monkeypatch, tmp_path
):
    render_mock = MagicMock()
    controller = prepare_replace_database_test(
        monkeypatch, tmp_path, render_mock
    )
    run_state = controller.load_run_state.return_value
    run_state["phase"] = "requested"
    run_state.pop("replacement_project_id")
    controller.check_neon_project_quota = AsyncMock(
        side_effect=RuntimeError("A Neon-projektkvóta betelt.")
    )
    maintenance_mode = MagicMock()
    monkeypatch.setattr(
        "maintenance.controller.set_maintenance_mode",
        maintenance_mode,
    )

    with pytest.raises(RuntimeError, match="kvóta betelt"):
        await controller.replace_database()

    controller.check_neon_project_quota.assert_awaited_once()
    controller.verify_backend_write_gate.assert_not_awaited()
    maintenance_mode.assert_not_called()


def test_synchronize_postgres_sequences_aligns_all_auto_id_tables(monkeypatch):
    connection = MagicMock()
    engine = MagicMock()
    engine.begin.return_value.__enter__.return_value = connection
    monkeypatch.setattr("maintenance.controller.create_engine", lambda _: engine)

    MaintenanceController.synchronize_postgres_sequences(
        "postgresql://test:test@localhost/replacement"
    )

    statements = [str(call.args[0]) for call in connection.execute.call_args_list]
    assert len(statements) == 5
    assert all("pg_get_serial_sequence" in statement for statement in statements)
    for table in (
        "maintenance_state",
        "customers",
        "masseurs",
        "services",
        "appointments",
    ):
        assert any(f"FROM {table}" in statement for statement in statements)
    engine.dispose.assert_called_once()


def test_completed_maintenance_request_is_not_replaced(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "original-project")

    controller = MaintenanceController()
    controller.load_maintenance_request = MagicMock(
        return_value={
            "request_id": "TEST-MAINT-COMPLETE",
            "target_project_id": "original-project",
            "authorized": True,
            "completed": True,
        }
    )

    result = asyncio.run(controller.replace_database())

    assert result["success"] is False
    assert "már teljesítve" in result["message"]


@pytest.mark.asyncio
async def test_completed_request_repairs_active_neon_configuration(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "original-project")
    monkeypatch.setenv(
        "NEON_DIRECT_URL",
        "postgresql://test:test@localhost/original",
    )
    set_key_mock = MagicMock()
    monkeypatch.setattr("maintenance.controller.set_key", set_key_mock)

    controller = MaintenanceController()
    request = {
        "request_id": "TEST-MAINT-COMPLETE",
        "target_project_id": "original-project",
        "authorized": True,
        "completed": True,
    }
    controller.load_maintenance_request = MagicMock(return_value=request)
    controller.load_run_state = MagicMock(
        return_value={
            "request_id": "TEST-MAINT-COMPLETE",
            "source_project_id": "original-project",
            "phase": "completed",
            "active_project_id": "replacement-project",
        }
    )
    controller.provider.get_project_connection_details = AsyncMock(
        return_value={
            "uri": "postgresql://test:test@localhost/replacement",
        }
    )

    result = await controller.replace_database()

    assert result["success"] is True
    assert result["project_id"] == "replacement-project"
    assert set_key_mock.call_args_list == [
        call(
            str(ENV_FILE),
            "NEON_PROJECT_ID",
            "replacement-project",
        ),
        call(
            str(ENV_FILE),
            "NEON_DIRECT_URL",
            "postgresql://test:test@localhost/replacement",
        ),
    ]
    assert os.environ["NEON_PROJECT_ID"] == "replacement-project"
    assert os.environ["NEON_DIRECT_URL"] == (
        "postgresql://test:test@localhost/replacement"
    )


def test_unauthorized_maintenance_request_is_rejected(monkeypatch):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "original-project")

    controller = MaintenanceController()
    controller.load_maintenance_request = MagicMock(
        return_value={
            "request_id": "TEST-MAINT-DENIED",
            "target_project_id": "original-project",
            "authorized": False,
            "completed": False,
        }
    )

    result = asyncio.run(controller.replace_database())

    assert result["success"] is False
    assert "nincs engedélyezve" in result["message"]


def test_database_snapshot_checks_records_relations_and_booking_rule(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "test-project-id")
    source_url = f"sqlite:///{tmp_path / 'source.db'}"
    target_url = f"sqlite:///{tmp_path / 'target.db'}"
    source_engine = create_engine(source_url)
    target_engine = create_engine(target_url)

    for database_engine in (source_engine, target_engine):
        Base.metadata.create_all(bind=database_engine)
        with Session(database_engine) as session:
            session.add_all([
                Customer(
                    id=1,
                    name="Test Customer",
                    email="customer@example.invalid",
                    phone="+3612345678",
                ),
                Masseur(id=1, name="Test Masseur", active=True),
                Service(
                    id=1,
                    name="Test Service",
                    description="Test",
                    duration=60,
                    price=10000,
                    active=True,
                ),
                Appointment(
                    id=1,
                    customer_id=1,
                    masseur_id=1,
                    service_id=1,
                    start_at=datetime(2027, 1, 1, 10, 0),
                    status="booked",
                ),
                Appointment(
                    id=2,
                    customer_id=1,
                    masseur_id=1,
                    service_id=1,
                    start_at=datetime(2027, 1, 1, 11, 0),
                    status="booked",
                ),
            ])
            session.commit()

    controller = MaintenanceController()
    source_snapshot = controller.get_database_snapshot(source_url)
    target_snapshot = controller.get_database_snapshot(target_url)

    assert source_snapshot == target_snapshot
    assert source_snapshot["appointments"][0]["customer_id"] == 1
    assert source_snapshot["booking_rule"] == [
        {"appointment_ids": [1, 2], "overlap": False}
    ]

    with Session(target_engine) as session:
        session.get(Service, 1).duration = 90
        session.commit()

    changed_snapshot = controller.get_database_snapshot(target_url)
    assert changed_snapshot != source_snapshot
    assert changed_snapshot["booking_rule"] == [
        {"appointment_ids": [1, 2], "overlap": True}
    ]

    source_engine.dispose()
    target_engine.dispose()


@pytest.mark.asyncio
async def test_interrupted_project_creation_does_not_create_duplicate(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("NEON_API_KEY", "test-api-key")
    monkeypatch.setenv("NEON_PROJECT_ID", "source-project")
    monkeypatch.setenv(
        "NEON_DIRECT_URL",
        "postgresql://test:test@localhost/source",
    )

    backup_path = tmp_path / "final.dump"
    backup_path.write_text("test backup")
    controller = MaintenanceController()
    controller.load_maintenance_request = MagicMock(
        return_value={
            "request_id": "TEST-UNCERTAIN-CREATE",
            "target_project_id": "source-project",
            "authorized": True,
            "completed": False,
        }
    )
    controller.load_run_state = MagicMock(
        return_value={
            "request_id": "TEST-UNCERTAIN-CREATE",
            "source_project_id": "source-project",
            "phase": "backup_created",
            "backup_path": str(backup_path),
            "replacement_name": "massage-salon-replacement-test-uncertain-create",
            "creation_started": True,
        }
    )
    controller.save_run_state = MagicMock()
    controller.provider.find_projects_by_name = AsyncMock(return_value=[])
    controller.provider.create_replacement_project = AsyncMock()
    monkeypatch.setattr(
        controller,
        "audit_log_path",
        lambda: tmp_path / "logs" / "replacement.jsonl",
    )

    with pytest.raises(RuntimeError, match="nem egyértelmű"):
        await controller.replace_database()

    controller.provider.find_projects_by_name.assert_awaited_once()
    controller.provider.create_replacement_project.assert_not_awaited()