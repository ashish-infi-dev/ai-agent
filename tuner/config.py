from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql://tuner:tuner_secret@localhost:15432/saas_demo"
    sandbox_database_url: str = "postgresql://tuner:tuner_secret@localhost:15433/saas_sandbox"
    slow_query_threshold_ms: float = 500.0
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    output_dir: Path = Path("./output")

    @property
    def llm_enabled(self) -> bool:
        return bool(self.openai_api_key.strip())


settings = Settings()
