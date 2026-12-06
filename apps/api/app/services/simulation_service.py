from typing import Sequence

import asyncpg

from app.db.runs import RunRow as Simulation
from app.schemas.alpha import SimulationStatus
from app.crud.simulation import get_simulation, get_simulations, create_simulation
from app.schemas.alpha import SimulationCreate


class SimulationService:
    def __init__(self, db: asyncpg.Connection):
        self.db = db

    async def list_user_simulations(
        self,
        user_id: int,
        page: int = 1,
        size: int = 20,
        alpha_id: int | None = None,
        status: SimulationStatus | None = None,
    ) -> tuple[int, Sequence[Simulation]]:
        return await get_simulations(
            self.db,
            page=page,
            size=size,
            user_id=user_id,
            alpha_id=alpha_id,
            status=status,
        )

    async def get_simulation(self, simulation_id: int) -> Simulation | None:
        return await get_simulation(self.db, simulation_id)

    async def create_simulation(
        self,
        simulation_in: SimulationCreate,
        user_id: int,
    ) -> Simulation:
        return await create_simulation(self.db, simulation_in, user_id)

    async def cancel_simulation(self, simulation_id: int, user_id: int) -> Simulation:
        simulation = await get_simulation(self.db, simulation_id)
        if not simulation:
            raise ValueError("Simulation not found")

        if simulation.user_id != user_id:
            raise PermissionError("Not authorized to cancel this simulation")

        from app.crud.simulation import cancel_simulation as crud_cancel
        return await crud_cancel(self.db, simulation)
