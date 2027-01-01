"""Tests for application configuration validation."""

import pytest

from services.shared.config import (
    ENV_FILE,
    MIN_SECRET_KEY_LENGTH,
    PLACEHOLDER_SECRET_KEYS,
    Settings,
)


def test_settings_reject_placeholder_secret_key():
    """E1: the shipped placeholder must refuse to boot.

    Project API keys are HMAC-SHA256 over the project id keyed by SECRET_KEY,
    so anyone who knows the default can derive a valid key for any project.
    Failing at startup is what surfaces a weak value at all.
    """
    for placeholder in PLACEHOLDER_SECRET_KEYS:
        with pytest.raises(ValueError, match="placeholder"):
            Settings(_env_file=None, secret_key=placeholder)


def test_settings_reject_short_secret_key():
    with pytest.raises(ValueError, match="at least 32"):
        Settings(_env_file=None, secret_key="short")


def test_settings_accept_a_strong_secret_key():
    strong = "x" * (MIN_SECRET_KEY_LENGTH + 1)
    settings = Settings(_env_file=None, secret_key=strong)
    assert settings.secret_key == strong


def test_settings_load_the_shipped_env_template():
    """The template also carries keys that only docker compose reads."""
    template = ENV_FILE.with_name(".env.example")
    assert "POSTGRES_PASSWORD" in template.read_text(encoding="utf-8")
    Settings(_env_file=template, secret_key="x" * MIN_SECRET_KEY_LENGTH)


def test_prod_proxy_replaces_the_header_the_api_trusts():
    """Trusting every peer is only safe if nginx discards the client's header."""
    infra = ENV_FILE.with_name("infra")
    compose = (infra / "docker-compose.prod.yml").read_text(encoding="utf-8")
    nginx = (infra / "nginx.conf").read_text(encoding="utf-8")
    assert "FORWARDED_ALLOW_IPS=*" in compose
    assert nginx.count("X-Forwarded-For $") == 1
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in nginx
