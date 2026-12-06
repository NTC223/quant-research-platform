from fastapi import APIRouter

from app.api.v1.endpoints import (
    auth,
    users,
    alphas,
    simulations,
    health,
    leaderboard,
    community,
    community_faq,
    community_uploads,
    requests,
    profile,
    challenge,
    admins,
    pool_dag,
    data_catalog,
)
from app.core.config import get_settings


def build_api_router(pool_dag_only: bool) -> APIRouter:
    router = APIRouter()
    if pool_dag_only:
        router.include_router(health.router, tags=["Health"])
        router.include_router(pool_dag.router, prefix="/pool-dag", tags=["Pool DAG"])
        return router

    router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
    router.include_router(users.router, prefix="/users", tags=["Users"])
    router.include_router(alphas.router, prefix="/alphas", tags=["Alphas"])
    router.include_router(simulations.router, prefix="/simulations", tags=["Simulations"])
    router.include_router(health.router, tags=["Health"])
    router.include_router(leaderboard.router, tags=["Leaderboard"])
    router.include_router(community.router, prefix="/community", tags=["Community"])
    router.include_router(community_faq.router, prefix="/community/faq", tags=["Community FAQ"])
    router.include_router(community_uploads.router, prefix="/community/uploads", tags=["Community Uploads"])
    router.include_router(requests.router, prefix="/requests", tags=["Requests"])
    router.include_router(profile.router, prefix="/profile", tags=["Profile"])
    router.include_router(data_catalog.router, prefix="/data", tags=["Data"])
    router.include_router(challenge.router, prefix="/challenge", tags=["Challenge"])
    router.include_router(admins.router, prefix="/admins", tags=["Admins"])
    return router


api_router = build_api_router(get_settings().pool_dag_only)
