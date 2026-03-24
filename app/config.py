from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # API
    api_key: str = ""  # If empty, auth is disabled
    cors_origins: list[str] = ["*"]
    data_dir: str = "/data"
    max_upload_bytes: int = 2 * 1024 * 1024 * 1024  # 2GB

    # Models
    whisper_model: str = "whisper-1"
    claude_model: str = "claude-sonnet-4-6"
    pyannote_model: str = "precision-2"

    # Clip defaults
    min_clip_duration: int = 10
    max_clip_duration: int = 60
    max_clips: int = 15

    # Audio extraction
    audio_sample_rate: int = 16000
    audio_channels: int = 1
    audio_format: str = "mp3"
    audio_quality: str = "5"

    # Chunking
    max_chunk_size_bytes: int = 24 * 1024 * 1024
    max_chunk_duration: int = 30 * 60
    chunk_overlap_seconds: float = 2.0

    # Retry
    max_retries: int = 3
    retry_delay: float = 2.0
    retry_backoff: float = 2.0

    # Workers
    max_workers: int = 2

    # Cleanup
    job_ttl_hours: int = 24

    # API keys (from env)
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    pyannote_api_key: str = ""

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
