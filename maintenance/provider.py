import os
import asyncio
import logging

import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


class NeonProvider:
    """Kapcsolatot biztosít a Neon PostgreSQL API-jához."""

    BASE_URL = "https://console.neon.tech/api/v2"

    def __init__(self):
        self.api_key = os.getenv("NEON_API_KEY")
        self.project_id = os.getenv("NEON_PROJECT_ID")

        if not self.api_key:
            raise ValueError("Hiányzik a NEON_API_KEY konfiguráció.")

        if not self.project_id:
            raise ValueError("Hiányzik a NEON_PROJECT_ID konfiguráció.")

        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def get_project_status(self, max_attempts: int = 3) -> dict:
        """Lekéri a Neon-projekt adatait, hiba esetén újrapróbálkozik."""

        url = f"{self.BASE_URL}/projects/{self.project_id}"

        async with httpx.AsyncClient(timeout=15.0) as client:

            for attempt in range(1, max_attempts + 1):

                try:
                    response = await client.get(
                        url,
                        headers=self.headers
                    )

                    response.raise_for_status()

                    logger.info("Neon projekt sikeresen lekérdezve.")

                    project_data = response.json()

                    project = project_data.get("project", {})

                    logger.info("Neon projekt mezői: %s", sorted(project.keys()))

                    for key in (
                        "id",
                        "name",
                        "region_id",
                        "pg_version",
                        "created_at",
                        "updated_at",
                        "status",
                        "maintenance_scheduled_for",
                        "maintenance_starts_at",
                        "consumption_period_end",
                        "expires_at",
                    ):
                        if key in project:
                            logger.info("%s: %s", key, project[key])

                    return project_data

                    return response.json()

                except httpx.HTTPStatusError as error:

                    status_code = error.response.status_code

                    # A klienshibákat nem próbáljuk újra,
                    # kivéve a túl sok kérés (429) esetét.
                    if status_code < 500 and status_code != 429:
                        raise

                    logger.warning(
                        "Neon API hiba: %s. Próbálkozás: %s/%s",
                        status_code,
                        attempt,
                        max_attempts
                    )

                except (httpx.TimeoutException, httpx.NetworkError):
                    logger.warning(
                        "Hálózati hiba. Próbálkozás: %s/%s",
                        attempt,
                        max_attempts
                    )

                if attempt < max_attempts:
                    await asyncio.sleep(2 ** attempt)

        raise RuntimeError(
            "A Neon API három próbálkozás után sem volt elérhető."
        )
    async def create_replacement_project(
        self,
        project_name: str
    ) -> dict:
        """Új Neon-projekt létrehozása a meglévő projekt régiójában."""

        organization_id = os.getenv("NEON_ORGANIZATION_ID")

        if not organization_id:
            raise ValueError(
                "Hiányzik a NEON_ORGANIZATION_ID konfiguráció."
            )

        # A meglévő projekt régiójának lekérése
        current_data = await self.get_project_status()
        current_project = current_data.get("project", {})

        region_id = current_project.get("region_id")
        pg_version = current_project.get("pg_version")

        if not region_id:
            raise ValueError(
                "Nem sikerült lekérni a meglévő projekt régióját."
            )
        if pg_version is None:
            raise ValueError(
                "A meglévő Neon-projekt PostgreSQL-verziója nem ismert."
            )

        try:
            min_compute_cu = float(
                os.getenv("NEON_COMPUTE_MIN_CU", "0.25")
            )
            max_compute_cu = float(
                os.getenv("NEON_COMPUTE_MAX_CU", "1")
            )
        except ValueError as error:
            raise ValueError(
                "A Neon compute méretét számként kell megadni."
            ) from error

        if min_compute_cu < 0.25 or max_compute_cu < min_compute_cu:
            raise ValueError(
                "Érvénytelen Neon compute méret: minimum 0.25 CU szükséges, "
                "a maximum pedig nem lehet kisebb a minimumnál."
            )

        payload = {
            "project": {
                "name": project_name,
                "region_id": region_id,
                "pg_version": int(pg_version),
                "org_id": organization_id,
                "provisioner": "k8s-neonvm",
                "default_endpoint_settings": {
                    "autoscaling_limit_min_cu": min_compute_cu,
                    "autoscaling_limit_max_cu": max_compute_cu,
                },
            }
        }

        url = f"{self.BASE_URL}/projects"

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                headers=self.headers,
                json=payload
            )

            response.raise_for_status()

            result = response.json()

        new_project = result.get("project", {})

        logger.info(
            "Új Neon-projekt létrehozva: %s",
            new_project.get("id")
        )

        return result

    async def find_projects_by_name(self, project_name: str) -> list[dict]:
        """Finds exact-name projects to reconcile an uncertain create request."""

        organization_id = os.getenv("NEON_ORGANIZATION_ID")
        if not organization_id:
            raise ValueError(
                "Hiányzik a NEON_ORGANIZATION_ID konfiguráció."
            )

        projects = []
        cursor = None

        async with httpx.AsyncClient(timeout=30.0) as client:
            for _ in range(10):
                params = {"org_id": organization_id, "limit": 100}
                if cursor:
                    params["cursor"] = cursor

                response = await client.get(
                    f"{self.BASE_URL}/projects",
                    headers=self.headers,
                    params=params,
                )
                response.raise_for_status()
                result = response.json()

                projects.extend(
                    project
                    for project in result.get("projects", [])
                    if project.get("name") == project_name
                )

                cursor = result.get("pagination", {}).get("cursor")
                if not cursor:
                    return projects

        raise RuntimeError(
            "A Neon-projektek listázása nem fejeződött be; "
            "az erőforrás állapota bizonytalan."
        )

    async def list_projects(self) -> list[dict]:
        """Lekéri a Neon-szervezet összes aktív projektjét."""

        organization_id = os.getenv("NEON_ORGANIZATION_ID")
        if not organization_id:
            raise ValueError(
                "Hiányzik a NEON_ORGANIZATION_ID konfiguráció."
            )

        projects = []
        cursor = None
        seen_cursors = set()

        async with httpx.AsyncClient(timeout=30.0) as client:
            while True:
                params = {"org_id": organization_id, "limit": 400}
                if cursor:
                    if cursor in seen_cursors:
                        raise RuntimeError(
                            "A Neon-projektek lapozása ismétlődő kurzort adott."
                        )
                    seen_cursors.add(cursor)
                    params["cursor"] = cursor

                response = await client.get(
                    f"{self.BASE_URL}/projects",
                    headers=self.headers,
                    params=params,
                )
                response.raise_for_status()
                result = response.json()

                if result.get("unavailable"):
                    raise RuntimeError(
                        "A Neon nem adott teljes projektlistát; "
                        "a kvóta nem ellenőrizhető biztonságosan."
                    )

                projects.extend(result.get("projects", []))
                cursor = result.get("pagination", {}).get("cursor")
                if not cursor:
                    return projects

    async def get_connection_uri(
        self,
        project_id: str,
        database_name: str,
        role_name: str,
        branch_id: str | None = None,
    ) -> str:
        """Lekéri a PostgreSQL adatbázis kapcsolati URL-jét."""

        url = f"{self.BASE_URL}/projects/{project_id}/connection_uri"

        params = {
            "database_name": database_name,
            "role_name": role_name,
            "pooled": "false",
        }

        if branch_id:
            params["branch_id"] = branch_id

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=self.headers,
                params=params,
            )

            response.raise_for_status()

            result = response.json()

        return result["uri"]

    async def get_project_connection_details(
        self,
        project_id: str,
    ) -> dict:
        """Automatikusan megkeresi a projekt adatbázis-kapcsolatát."""

        async with httpx.AsyncClient(timeout=30.0) as client:

            # Branchek lekérése
            response = await client.get(
                f"{self.BASE_URL}/projects/{project_id}/branches",
                headers=self.headers,
            )
            response.raise_for_status()

            branches = response.json()["branches"]

            primary_branch = next(
                (branch for branch in branches if branch.get("primary")),
                None,
            )

            if primary_branch is None:
                raise RuntimeError("Nem található alapértelmezett branch.")

            branch_id = primary_branch["id"]

            # Adatbázisok lekérése
            response = await client.get(
                f"{self.BASE_URL}/projects/{project_id}/branches/{branch_id}/databases",
                headers=self.headers,
            )
            response.raise_for_status()

            databases = response.json()["databases"]

            if not databases:
                raise RuntimeError("Nem található adatbázis.")

            database_name = databases[0]["name"]

            # Szerepkörök lekérése
            response = await client.get(
                f"{self.BASE_URL}/projects/{project_id}/branches/{branch_id}/roles",
                headers=self.headers,
            )
            response.raise_for_status()

            roles = response.json()["roles"]

            if not roles:
                raise RuntimeError("Nem található adatbázis-szerepkör.")

            preferred_role = f"{database_name}_owner"

            role_name = next(
                (
                    role["name"]
                    for role in roles
                    if role["name"] == preferred_role
                ),
                roles[0]["name"],
            )

        # Kapcsolati URL lekérése
        uri = await self.get_connection_uri(
            project_id=project_id,
            database_name=database_name,
            role_name=role_name,
            branch_id=branch_id,
        )

        logger.info("Az új adatbázis kapcsolata sikeresen lekérve.")

        return {
            "project_id": project_id,
            "branch_id": branch_id,
            "database_name": database_name,
            "role_name": role_name,
            "uri": uri,
        }

class RenderProvider:
    """Kapcsolatot biztosít a Render API-jához."""

    BASE_URL = "https://api.render.com/v1"

    def __init__(self):
        self.api_key = os.getenv("RENDER_API_KEY")
        self.service_id = os.getenv("RENDER_SERVICE_ID")

        if not self.api_key:
            raise ValueError("Hiányzik a RENDER_API_KEY konfiguráció.")

        if not self.service_id:
            raise ValueError("Hiányzik a RENDER_SERVICE_ID konfiguráció.")

        self.headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def update_database_url(self, database_url: str) -> dict:
        """Frissíti a Render szolgáltatás DATABASE_URL változóját."""

        url = (
            f"{self.BASE_URL}/services/"
            f"{self.service_id}/env-vars/DATABASE_URL"
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.put(
                url,
                headers=self.headers,
                json={"value": database_url},
            )

            response.raise_for_status()

        logger.info("A Render DATABASE_URL sikeresen frissítve.")

        return {"success": True}

    async def deploy_service(self) -> dict:
        """Új deploy indítása a frissített környezeti változókkal."""

        url = (
            f"{self.BASE_URL}/services/"
            f"{self.service_id}/deploys"
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url,
                headers=self.headers,
                json={"clearCache": "do_not_clear"},
            )

            response.raise_for_status()

            result = response.json()

        logger.info("Render deploy elindítva.")

        return result

    async def get_deploy_status(self, deploy_id: str) -> dict:
        """Lekéri egy Render deploy állapotát."""

        url = (
            f"{self.BASE_URL}/services/"
            f"{self.service_id}/deploys/{deploy_id}"
        )

        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                url,
                headers=self.headers
            )

            response.raise_for_status()

            return response.json()

    async def wait_for_deploy(
        self,
        deploy_id: str,
        max_attempts: int = 30,
        interval: int = 10
    ) -> bool:
        """Megvárja a Render deploy befejezését."""

        for attempt in range(max_attempts):
            result = await self.get_deploy_status(deploy_id)

            status = result.get("status", "").lower()

            logger.info(
                "Render deploy állapota: %s (%s/%s)",
                status,
                attempt + 1,
                max_attempts
            )

            if status == "live":
                logger.info("A Render deploy sikeresen befejeződött.")
                return True

            if status in ("failed", "canceled"):
                logger.error("A Render deploy sikertelen: %s", status)
                return False

            await asyncio.sleep(interval)

        logger.error("A Render deploy ellenőrzése időtúllépés miatt leállt.")
        return False