"""All settings come from environment variables (or a local .env file)."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://genie:genie@127.0.0.1:55432/genie"
    public_url: str = "http://127.0.0.1:8000"
    # Where Genie reaches its own MCP server. Empty means "this process".
    internal_mcp_url: str = ""
    port: int = 8000

    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_model: str = "gemini-3.5-flash-lite"

    stage_seconds: int = 30  # how long an order stays in each lifecycle stage
    confirmation_minutes: int = 10
    high_value_limit: int = 2000
    token_days: int = 60
    eval_tokens_per_minute: int = 60

    @property
    def db_url(self) -> str:
        """Neon gives postgres:// URLs; SQLAlchemy needs the driver name."""
        for prefix in ("postgres://", "postgresql://"):
            if self.database_url.startswith(prefix):
                return "postgresql+psycopg://" + self.database_url[len(prefix):]
        return self.database_url

    @property
    def mcp_url(self) -> str:
        return self.internal_mcp_url or f"http://127.0.0.1:{self.port}/mcp"


settings = Settings()
