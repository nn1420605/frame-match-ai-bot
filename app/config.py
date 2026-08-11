from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    bot_token: str = Field(min_length=20)
    max_image_mb: int = Field(default=15, ge=1, le=20)
    vision_enabled: bool = False
    ollama_url: str = "http://localhost:11434"
    vision_model: str = "gemma3:4b"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    return Settings()
