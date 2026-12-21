# app/core/config.py
import logging
from typing import Optional, List, Any
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # App Settings
    APP_NAME: str = "MindMate"
    APP_VERSION: str = "2.0.0"
    DEBUG: bool = False
    
    # Server Settings
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    
    # Security Settings
    SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    
    # Database Settings
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_NAME: str = "mindmatedb"
    DB_USER: str
    DB_PASSWORD: str
    DB_MAX_CONNECTIONS: int = 20
    DB_TIMEOUT: int = 30
    DB_POOL_PRE_PING: bool = True
    DB_ECHO: bool = False
    
    # CORS Settings
    ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:5173,http://127.0.0.1:5173,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000"
    
    # Super Admin Settings (Optional - for initial setup)
    ADMIN_REGISTRATION_KEY: Optional[str] = None
    ADMIN_REGISTRATION_KEY_HASH: Optional[str] = None
    SUPER_ADMIN_FIRST_NAME: Optional[str] = None
    SUPER_ADMIN_LAST_NAME: Optional[str] = None
    SUPER_ADMIN_EMAIL: Optional[str] = None
    SUPER_ADMIN_PASSWORD: Optional[str] = None
    
    # SMTP Settings
    SMTP_SERVER: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    EMAILS_FROM_EMAIL: Optional[str] = None
    EMAILS_FROM_NAME: str = "MindMate"

    # LLM / Agent Settings (merged from app/agents/core/config.py — CQ-13)
    qwen_api_key: str = ""
    qwen_base_url: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    qwen_model: str = "qwen-plus"

    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "llama-3.3-70b-versatile"

    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "google/gemini-2.0-flash:free"

    cerebras_api_key: str = ""
    cerebras_base_url: str = "https://api.cerebras.ai/v1"
    cerebras_model: str = "llama3.1-70b"

    summarizer_llm_model: str = "qwen-plus"
    llm_temperature: float = 0.7
    llm_max_tokens: int = 1024
    llm_timeout: int = 60
    llm_max_retries: int = 3

    # Crisis Helplines (D22-04: configurable; update verified_on after clinical owner sign-off)
    CRISIS_EMERGENCY_SERVICES: str = "Rescue 1122 or Police 15 (availability varies by region)"
    CRISIS_ROZAN_NUMBER: str = "0304-111-1741"
    CRISIS_UMANG_NUMBER: str = "0311-7786264"
    CRISIS_HELPLINES_VERIFIED_ON: str = "pending-clinical-verification"

    # Clinical LLM Provider Governance (D22-12)
    ALLOW_FREE_TIER_CLINICAL_LLM: bool = False
    MAX_INTERVIEW_TURNS: int = 25

    @field_validator("SMTP_SERVER", mode="before")
    @classmethod
    def validate_smtp_server(cls, v: Any, info) -> str:
        # If SMTP_URL is in values (from env), use it
        if not v:
            return "smtp.gmail.com"
        # Strip http:// or https:// if provided in env as SMTP_URL
        if isinstance(v, str):
            return v.replace("http://", "").replace("https://", "")
        return v
    
    @property
    def allowed_origins_list(self) -> List[str]:
        """Parse ALLOWED_ORIGINS string to list."""
        if isinstance(self.ALLOWED_ORIGINS, str):
            return [origin.strip() for origin in self.ALLOWED_ORIGINS.split(',')]
        return self.ALLOWED_ORIGINS
    
    @field_validator('SECRET_KEY')
    @classmethod
    def validate_secret_key(cls, v):
        if not v:
            raise ValueError("SECRET_KEY must be set")
        if len(v) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters long")
        return v
    
    @field_validator('DB_USER')
    @classmethod
    def validate_db_user(cls, v):
        if not v:
            raise ValueError("DB_USER must be set")
        return v
    
    @field_validator('DB_PASSWORD')
    @classmethod
    def validate_db_password(cls, v):
        if not v:
            raise ValueError("DB_PASSWORD must be set")
        if len(v) < 8:
            raise ValueError("DB_PASSWORD must be at least 8 characters long")
        return v
    
    @property
    def database_url(self) -> str:
        """Get PostgreSQL connection URL."""
        return (
            f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@"
            f"{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
        )
    
    @property
    def safe_db_info(self) -> str:
        """Get safe database info for logging (without credentials)."""
        return f"{self.DB_USER}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"
    
    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=True,
        extra="ignore"
    )


# Create global settings instance
settings = Settings()

# Log configuration (safely)
logger.info(f"Application: {settings.APP_NAME} v{settings.APP_VERSION}")
logger.info(f"Database: {settings.safe_db_info}")
logger.info(f"Server: {settings.HOST}:{settings.PORT}")

