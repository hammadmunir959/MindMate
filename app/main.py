import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import settings
from app.core.middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from app.db.session import engine

# Ensure all models are imported for SQLAlchemy metadata registration
from app.models.admin import Admin  # noqa: F401
from app.models.patient import Patient  # noqa: F401
from app.models.specialist import Specialist  # noqa: F401
from app.models.forum import ForumQuestion, ForumAnswer  # noqa: F401
from app.models.appointment import Appointment  # noqa: F401
from app.models.consent import PatientConsent  # noqa: F401
from app.models.audit import PhiAccessLog  # noqa: F401

from app.api.v1.endpoints import specialists, patients, admins, forum, appointments, auth, agent

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema is managed exclusively by Alembic (D21-16, D21-23).
    yield

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan
)

# Set up CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)

# Include routers
app.include_router(auth.router, prefix="/api/v1/auth", tags=["authentication"])
app.include_router(specialists.router, prefix="/api/v1/specialists", tags=["specialists"])
app.include_router(patients.router, prefix="/api/v1/patients", tags=["patients"])
app.include_router(admins.router, prefix="/api/v1/admins", tags=["admins"])
app.include_router(forum.router, prefix="/api/v1/forum", tags=["forum"])
app.include_router(appointments.router, prefix="/api/v1/appointments", tags=["appointments"])
app.include_router(agent.router, prefix="/api/v1/agent", tags=["agent"])

@app.get("/health")
def health_check():
    db_ok = True
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "ok" if db_ok else "error",
        "app": settings.APP_NAME,
    }
