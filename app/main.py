from fastapi import Depends, FastAPI

from app.api.ask import router as ask_router
from app.api.catalog import router as catalog_router
from app.api.figures import router as figures_router
from app.api.health import router as health_router
from app.api.ingest import router as ingest_router
from app.auth.jwt import AuthUser, require_user

app = FastAPI(title="EdZul Learn", version="0.1.0")
app.include_router(health_router)
app.include_router(ask_router)
app.include_router(catalog_router)
app.include_router(ingest_router)
app.include_router(figures_router)


@app.get("/v1/whoami")
def whoami(user: AuthUser = Depends(require_user)) -> dict:
    return {
        "userId": user.user_id,
        "userType": user.user_type,
        "tenantId": user.tenant_id,
    }
