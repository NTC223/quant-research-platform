import asyncio
import importlib
from app.consumer_k8s import SimulationConsumer

_main = importlib.import_module("app.main")

_main.SimulationConsumer = SimulationConsumer

if __name__ == "__main__":
    asyncio.run(_main.main())
