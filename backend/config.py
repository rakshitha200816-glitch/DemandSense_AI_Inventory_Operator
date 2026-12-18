"""Application configuration loaded from environment variables."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    BASE_DIR = BASE_DIR
    DATA_DIR = BASE_DIR / "backend" / "data"
    UPLOAD_DIR = DATA_DIR / "uploads"
    SAMPLE_DATA_DIR = BASE_DIR / "sample_data"

    SECRET_KEY = os.getenv("SECRET_KEY", "demandsense-uc47-dev-secret-key-2026-32plus")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "demandsense-uc47-jwt-signing-secret-key-2026")
    JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "12"))
    REVIEW_TOKEN_EXPIRY_HOURS = int(os.getenv("REVIEW_TOKEN_EXPIRY_HOURS", "24"))

    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        f"sqlite:///{(DATA_DIR / 'demandsense.db').as_posix()}",
    )

    MAX_UPLOAD_SIZE_BYTES = int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(10 * 1024 * 1024)))
    ALLOWED_EXTENSIONS = {".csv", ".xlsx"}

    SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER = os.getenv("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
    SMTP_FROM = os.getenv("SMTP_FROM", "demandsense-ai@retail-ops.local")
    BUYER_DEFAULT_EMAIL = os.getenv("BUYER_DEFAULT_EMAIL", "buyer@demandsense-retail.local")
    APP_BASE_URL = os.getenv("APP_BASE_URL", "http://127.0.0.1:5000")
