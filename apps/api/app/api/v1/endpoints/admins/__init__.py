from fastapi import APIRouter

from app.api.v1.endpoints.admins import (
    audit,
    faq,
    moderation,
    overview,
    requests,
    resources,
    staff,
    topics,
)

router = APIRouter()

router.include_router(staff.router)
router.include_router(moderation.router, prefix="/moderation", tags=["Admins Moderation"])
router.include_router(topics.router, prefix="/topics", tags=["Admins Topics"])
router.include_router(faq.router, prefix="/faq", tags=["Admins FAQ"])
router.include_router(audit.router, prefix="/audit", tags=["Admins Audit"])
router.include_router(overview.router, prefix="/overview", tags=["Admins Overview"])
router.include_router(resources.router, prefix="/resources", tags=["Admins Resources"])
router.include_router(requests.router, prefix="/requests", tags=["Admins Requests"])
