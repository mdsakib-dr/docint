from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://docint:docint@localhost:5432/docint"
    redis_url: str = "redis://localhost:6379/0"
    upload_dir: str = "/data/uploads"

    ocr_engine: str = "tesseract"
    ocr_langs: str = "eng"
    ocr_dpi: int = 300
    min_text_chars_per_page: int = 40
    max_upload_mb: int = 200
    max_pdf_pages: int = 5000
    pdf_chunk_pages: int = 25


@lru_cache
def get_settings() -> Settings:
    return Settings()
