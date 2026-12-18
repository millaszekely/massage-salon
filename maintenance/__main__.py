import asyncio
import logging

from maintenance.controller import MaintenanceController


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)


async def main():
    """Elindítja a karbantartó programot."""

    controller = MaintenanceController()

    try:
        result = await controller.check_database_status()

        if result["success"]:
            print("A Neon projekt elérhető.")
        else:
            print("Nem sikerült elérni a Neon projektet.")

        controller.start_scheduler()

        print("A karbantartó program fut. Leállítás: Ctrl+C")

        while True:
            await asyncio.sleep(1)

    except KeyboardInterrupt:
        print("A karbantartó program leáll.")

    finally:
        controller.stop_scheduler()


if __name__ == "__main__":
    asyncio.run(main())