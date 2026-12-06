__all__ = ["Worker", "main", "SimulationConsumer"]


def __getattr__(name: str):
    if name in ("Worker", "main"):
        from app import main as _main
        return getattr(_main, name)
    if name == "SimulationConsumer":
        from app.consumer import SimulationConsumer
        return SimulationConsumer
    raise AttributeError(f"module 'app' has no attribute {name!r}")
