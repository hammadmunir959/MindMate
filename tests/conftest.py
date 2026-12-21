import os
import uuid
from datetime import date, timedelta
from typing import Callable, Generator

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

# Ensure all models are registered with Base.metadata
import app.main  # noqa: F401
from app.core.config import settings
from app.core.security import create_access_token, get_password_hash
from app.db.session import get_db
from app.main import app
from app.models.admin import Admin
from app.models.base import Base
from app.models.enums import (
    AccountStatusEnum,
    AdminRoleEnum,
    ApprovalStatusEnum,
    AvailabilityStatusEnum,
    GenderEnum,
    SpecialistTypeEnum,
    USERTYPE,
)
from app.models.patient import Patient
from app.models.specialist import Specialist


def _resolve_test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        url = (
            f"postgresql://{settings.DB_USER}:{settings.DB_PASSWORD}@"
            f"{settings.DB_HOST}:{settings.DB_PORT}/mindmate_test"
        )
    if url.rstrip("/").endswith(f"/{settings.DB_NAME}") and "test" not in settings.DB_NAME:
        raise RuntimeError("Refusing to run tests against the primary dev database.")
    return url


@pytest.fixture(scope="session")
def test_engine():
    engine = create_engine(_resolve_test_database_url(), pool_pre_ping=True)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    testing_session_local = sessionmaker(autocommit=False, autoflush=False, bind=connection)
    session = testing_session_local()

    # Keep endpoint commits inside an outer rolled-back transaction via SAVEPOINT
    nested = connection.begin_nested()

    @event.listens_for(session, "after_transaction_end")
    def restart_savepoint(sess, trans):
        nonlocal nested
        if trans.nested and not trans._parent.nested:
            nested = connection.begin_nested()

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def auth_headers() -> Callable[[uuid.UUID, str], dict[str, str]]:
    def _headers(user_id: uuid.UUID, user_type: str) -> dict[str, str]:
        token = create_access_token(
            subject=user_id,
            user_type=user_type,
            expires_delta=timedelta(minutes=30),
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers


@pytest.fixture
def make_patient(db_session: Session) -> Callable[..., Patient]:
    def _create(
        email: str | None = None,
        password: str = "StrongPass123!",
        first_name: str = "Ali",
        last_name: str = "Khan",
        city: str = "Lahore",
        is_active: bool = True,
        is_verified: bool = True,
        is_deleted: bool = False,
    ) -> Patient:
        patient = Patient(
            first_name=first_name,
            last_name=last_name,
            email=email or f"patient-{uuid.uuid4().hex[:8]}@example.com",
            date_of_birth=date(1995, 5, 10),
            gender=GenderEnum.MALE,
            phone="03001234567",
            city=city,
            country="Pakistan",
            hashed_password=get_password_hash(password),
            account_status=AccountStatusEnum.ACTIVE,
            is_active=is_active,
            is_verified=is_verified,
            is_deleted=is_deleted,
        )
        db_session.add(patient)
        db_session.commit()
        db_session.refresh(patient)
        return patient

    return _create


@pytest.fixture
def make_specialist(db_session: Session) -> Callable[..., Specialist]:
    def _create(
        email: str | None = None,
        password: str = "StrongPass123!",
        first_name: str = "Dr. Sara",
        last_name: str = "Ahmed",
        city: str = "Lahore",
        approval_status: ApprovalStatusEnum = ApprovalStatusEnum.APPROVED,
        account_status: AccountStatusEnum = AccountStatusEnum.ACTIVE,
        availability_status: AvailabilityStatusEnum = AvailabilityStatusEnum.ACCEPTING_NEW_PATIENTS,
        is_verified: bool = True,
        is_deleted: bool = False,
    ) -> Specialist:
        specialist = Specialist(
            first_name=first_name,
            last_name=last_name,
            email=email or f"specialist-{uuid.uuid4().hex[:8]}@example.com",
            gender=GenderEnum.FEMALE,
            hashed_password=get_password_hash(password),
            specialist_type=SpecialistTypeEnum.PSYCHOLOGIST,
            years_experience=5,
            city=city,
            country="Pakistan",
            approval_status=approval_status,
            account_status=account_status,
            availability_status=availability_status,
            is_verified=is_verified,
            is_deleted=is_deleted,
        )
        db_session.add(specialist)
        db_session.commit()
        db_session.refresh(specialist)
        return specialist

    return _create


@pytest.fixture
def make_admin(db_session: Session) -> Callable[..., Admin]:
    def _create(
        email: str | None = None,
        password: str = "AdminPass123!",
        role: AdminRoleEnum = AdminRoleEnum.ADMIN,
        is_deleted: bool = False,
    ) -> Admin:
        admin = Admin(
            first_name="System",
            last_name="Admin",
            email=email or f"admin-{uuid.uuid4().hex[:8]}@example.com",
            role=role,
            status=AccountStatusEnum.ACTIVE,
            hashed_password=get_password_hash(password),
            is_active=True,
            is_deleted=is_deleted,
        )
        db_session.add(admin)
        db_session.commit()
        db_session.refresh(admin)
        return admin

    return _create


class _FakeStructuredRunnable:
    def __init__(self, output):
        self._output = output

    async def ainvoke(self, messages):
        return self._output


class FakeLLM:
    """Minimal fake chat model supporting ainvoke and with_structured_output."""

    def __init__(self, structured_outputs: dict, reply_text: str = "Hello, I hear you."):
        self._structured_outputs = structured_outputs
        self._reply_text = reply_text

    def with_structured_output(self, schema):
        if schema not in self._structured_outputs:
            raise AssertionError(f"Unexpected structured output schema: {schema}")
        return _FakeStructuredRunnable(self._structured_outputs[schema])

    async def ainvoke(self, messages):
        return AIMessage(content=self._reply_text)


@pytest.fixture
def make_fake_llm():
    def _factory(structured_outputs: dict, reply_text: str = "Hello, I hear you."):
        return lambda **kwargs: FakeLLM(structured_outputs, reply_text=reply_text)

    return _factory


@pytest.fixture
def patient_role() -> str:
    return USERTYPE.PATIENT.value

