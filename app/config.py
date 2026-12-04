from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://copilot:copilot@localhost:5432/copilot"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384
    llm_provider: str = "none"  # none | anthropic
    anthropic_api_key: str = ""
    llm_model: str = "claude-sonnet-5-5"
    ollama_base_url: str = "http://localhost:11434"
    workspace_dir: str = ".workspaces"
    max_file_bytes: int = 300_000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    min_dense_similarity: float = 0.35


settings = Settings()