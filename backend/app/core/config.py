from pydantic_settings import BaseSettings
from typing import List, Optional


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""
    
    # Database
    DATABASE_URL: str
    
    # JWT Configuration
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int
    REFRESH_TOKEN_EXPIRE_DAYS: int
    # Lifetime of a "Remember me on this computer" refresh token. It is renewed
    # on every refresh, so the user stays signed in as long as the app is opened
    # at least once within this window (effectively until they log out).
    REMEMBER_ME_REFRESH_TOKEN_EXPIRE_DAYS: int = 365
    
    # Application
    APP_NAME: str = "BWC Task Manager"
    DEBUG: bool = False

    # CORS
    # Comma-separated list of allowed origins. Kept as a plain string because
    # pydantic-settings would try to JSON-decode a List[str] env value.
    # Read it via the CORS_ALLOWED_ORIGINS_LIST property, never directly.
    CORS_ALLOWED_ORIGINS: str = "https://app.becausewecan.gr"

    # File Upload
    # Local folder used when Cloudflare R2 is not configured (local dev/tests).
    UPLOAD_DIR: str = "./uploads"

    # Cloudflare R2 (S3-compatible) object storage. When all four are set,
    # new uploads go to R2 instead of UPLOAD_DIR. Required in production:
    # Render's filesystem is wiped on every redeploy.
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET: str = ""

    # Chatbot / Groq LLM
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"
    CHATBOT_MAX_TOOL_ITERATIONS: int = 5
    CHATBOT_MAX_HISTORY_MESSAGES: int = 20
    CHATBOT_MAX_USER_MESSAGE_CHARS: int = 4000
    CHATBOT_REQUEST_TIMEOUT_SECONDS: float = 30.0
    
    @property
    def CORS_ALLOWED_ORIGINS_LIST(self) -> List[str]:
        """CORS_ALLOWED_ORIGINS split on commas, whitespace stripped, blanks dropped.

        Falls back to the production app origin if the variable is set but
        empty, so a blank env value cannot silently widen or blank out CORS.
        """
        origins = [o.strip() for o in self.CORS_ALLOWED_ORIGINS.split(",") if o.strip()]
        return origins or ["https://app.becausewecan.gr"]

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()
