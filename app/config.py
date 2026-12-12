from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "ChannelForge AI"
    database_url: str = "sqlite:///./channelforge.db"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    output_dir: str = "./output"
    media_dir: str = "./media"
    max_video_minutes: int = 10
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
