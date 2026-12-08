from fastapi import APIRouter

from app.db.session import database_ready

router = APIRouter(tags=["health"])


@router.get("/v1/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/v1/ready")
def ready() -> dict[str, bool | str]:
    ok = database_ready()
    return {"ready": ok, "database": "ok" if ok else "unavailable"}
