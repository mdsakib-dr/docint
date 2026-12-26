"""Application configuration, loaded from environment variables / `.env`.

Keeping every tunable here means the rest of the code never reads `os.environ`
directly (single source of truth, easy to override in tests).
"""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- infrastructure -----------------------------------------------------
    database_url: str = "postgresql+psycopg://docint:docint@localhost:5432/docint"
    redis_url: str = "redis://localhost:6379/0"
    upload_dir: str = "/data/uploads"

    # --- ingestion ----------------------------------------------------------
    ocr_engine: str = "tesseract"
    ocr_langs: str = "eng"
    ocr_dpi: int = 300
    min_text_chars_per_page: int = 40
    max_upload_mb: int = 200
    max_pdf_pages: int = 5000
    pdf_chunk_pages: int = 25
    max_files_per_upload: int = 50

    # --- extraction ---------------------------------------------------------
    # auto | anthropic | openai_compat | groq | ollama | heuristic
    llm_provider: str = "auto"
    anthropic_api_key: str = ""
    llm_model: str = "claude-3-5-haiku-latest"
    llm_model_escalate: str = "claude-3-5-sonnet-latest"
    # OpenAI-compatible endpoint (Groq, Ollama, vLLM, llama.cpp, fine-tuned adapter).
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_json_mode: bool = True
    max_llm_input_chars: int = 60_000
    escalate_below: float = 0.6
    max_segment_pages: int = 8
    prompt_version: str = "extract_v1.md"

    # --- validation ---------------------------------------------------------
    review_confidence: float = 0.75

    # --- search / embeddings ------------------------------------------------
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_provider: str = "hashing"   # hashing (offline) | sentence
    embedding_dim: int = 384
    min_semantic_score: float = 0.05

    # --- security / API -----------------------------------------------------
    api_key: str = ""                    # empty = auth disabled
    cors_origins: str = "http://localhost:3000"

    # --- workers ------------------------------------------------------------
    ingest_time_limit_s: int = 600
    llm_time_limit_s: int = 180
    task_always_eager: bool = False

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
