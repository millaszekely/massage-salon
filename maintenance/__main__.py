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
        controller.start_scheduler()
        print(
            "A karbantartó program fut; az első ellenőrzés azonnal elindul, "
            "majd az ütemezett ciklusok ismétlődnek. Leállítás: Ctrl+C"
        )

        while True:
            await asyncio.sleep(1)

    except KeyboardInterrupt:
        print("A karbantartó program leáll.")

    finally:
        controller.stop_scheduler()


if __name__ == "__main__":
    asyncio.run(main())