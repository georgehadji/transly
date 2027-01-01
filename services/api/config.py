"""Application configuration."""

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root .env, resolved absolutely so settings load identically no matter
# which directory the API, worker, or alembic is started from.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

# Minimum length for SECRET_KEY. Project API keys are HMAC-SHA256 over the
# project id keyed by this value, so its entropy is the only thing standing
# between an attacker and a forged key for any project.
MIN_SECRET_KEY_LENGTH = 32

# Values shipped in .env.example and in the class defaults below. Anyone can
# read them, so a deployment still using one has no secret at all.
PLACEHOLDER_SECRET_KEYS = frozenset(
    {
        "change-me",
        "generate-a-strong-random-secret-key-here",
    }
)


class Settings(BaseSettings):
    # extra="ignore": .env also holds POSTGRES_* for docker-compose.prod.yml, and
    # the default refuses to start on any key that is not a field here.
    model_config = SettingsConfigDict(
        env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql+asyncpg://transly:transly@localhost:5432/transly"
    database_sync_url: str = "postgresql://transly:transly@localhost:5432/transly"

    valkey_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    storage_type: str = "local"
    storage_path: str = "./storage"

    secret_key: str = "change-me"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    log_level: str = "INFO"
    max_upload_size_mb: int = 100
    rate_limit_per_minute: int = 120

    cors_origins: str = "http://localhost:3000"
    default_worker_concurrency: int = 4

    openrouter_api_key: str | None = None
    deepl_api_key: str | None = None

    # A2: retry QA-error segments on the strong tier. Off by default: it
    # multiplies cost whenever the QA signal is noisy, so it stays off until
    # per-pair false-positive rates are measured with the eval harness.
    escalation_enabled: bool = False

    # Send `reasoning: {enabled: false}` on OpenRouter calls.
    #
    # Measured on qwen3.7-plus translating one short sentence: 100 of 102
    # completion tokens were reasoning, and reasoning bills at the completion
    # rate, which is 4x the prompt rate on that model. Disabling it took the
    # call from $0.00014144 to $0.0000192 - 7.4x cheaper.
    #
    # That comparison has now been run. ro->el, 50 real corpus segments,
    # blind-judged, mean of adequacy and fluency:
    #
    #                    reasoning ON   reasoning OFF
    #   qwen3.7-max              4.76            4.80
    #   qwen3.7-plus             4.64            4.56
    #
    # One model up 0.04, the other down 0.08, both inside the +-0.15 that
    # repeat runs of the same eval already differ by. No measurable quality
    # cost for a 7.4x saving, so the default is now False.
    #
    # Two honest limits. This was measured on ONE pair with TWO models, and
    # ro->el is a comparatively easy Latin->Greek direction; the pairs where
    # every model struggles - Maori especially, where the cheap tier scores
    # 3.12 - were not tested with reasoning off. And because the setting is
    # global, the judge ran without reasoning in the OFF pass too, so the two
    # columns are not perfectly isolated. A cleaner test would vary reasoning
    # per call and hold the judge fixed. Set REASONING_ENABLED=true to revert.
    reasoning_enabled: bool = False

    # Required to list every project. Unset means the listing endpoint is
    # disabled, which is the safe default: without it, reading a project needs
    # its id, and ids are not enumerable.
    admin_api_key: str | None = None

    @field_validator("secret_key")
    @classmethod
    def _reject_weak_secret_key(cls, value: str) -> str:
        """Refuse to start on a placeholder or short SECRET_KEY.

        Failing at startup is deliberate. A weak value here is invisible at
        runtime - every request still succeeds - so nothing else would ever
        surface it.
        """
        if value in PLACEHOLDER_SECRET_KEYS:
            raise ValueError(
                "SECRET_KEY is still the example placeholder. Generate one with "
                '`python -c "import secrets; print(secrets.token_urlsafe(48))"` '
                "and set it in .env. Note that changing it invalidates every "
                "existing project API key."
            )
        if len(value) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters; "
                f"got {len(value)}. Project API keys are derived from it."
            )
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a list, parsed from the comma-separated setting."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
