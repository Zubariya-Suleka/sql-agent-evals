"""Settings read from the environment and `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # The agent's read-only role: gold SQL must be something the agent could run too.
    database_url: SecretStr = SecretStr("postgresql://agent_ro:agent-ro-dev@127.0.0.1:5433/olist")
    data_dir: Path = Path("data")

    # The eval runner asks the agent through its CLI, in a sql-agent checkout.
    sql_agent_dir: Path = Path("../sql-agent")
    # None: the agent's own default (AGENT_MODEL in sql-agent's .env).
    agent_model: str | None = None
    # The judge goes through llm-gateway too, on a different model from the agent's.
    gateway_url: str = "http://127.0.0.1:8100/v1"
    judge_model: str = "groq/openai/gpt-oss-120b"
    results_dir: Path = Path("results")


@lru_cache
def get_settings() -> Settings:
    return Settings()
