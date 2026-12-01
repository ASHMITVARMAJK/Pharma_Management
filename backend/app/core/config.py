from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    DATABASE_URL: str = "sqlite:///./pharma.db"
    SECRET_KEY: str = "dev-secret-change-me"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    CORS_ORIGINS: str = "http://localhost:5173"
    ENVIRONMENT: str = "development"  # set to "production" to enforce a real SECRET_KEY
    # --- E-mail alerts (off until you configure SMTP) ---
    EMAIL_ENABLED: bool = False
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""  # e.g. "PharmaERP <alerts@yourcompany.com>"
    SMTP_STARTTLS: bool = True  # port 587; set false + SMTP_SSL=true for port 465
    SMTP_SSL: bool = False
    EMAIL_DIGEST_HOUR: int = 8  # local hour (0-23) the daily digest goes out
    APP_URL: str = "http://localhost:5173"  # base link used inside e-mails
    AUTO_CREATE_TABLES: bool = True
    UPLOAD_DIR: str = "./uploads"
    MAX_UPLOAD_MB: int = 10
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_MIN: int = 600  # general API requests per IP per minute
    LOGIN_RATE_PER_MIN: int = 20  # login attempts per IP per minute
    LOCKOUT_ATTEMPTS: int = 5  # failed logins per account before temporary lock
    LOCKOUT_MINUTES: int = 15
    TRUST_PROXY: bool = False  # honour X-Forwarded-For (only behind your own reverse proxy)


settings = Settings()
