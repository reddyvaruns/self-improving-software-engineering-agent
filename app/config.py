"""Environment loading and validated application settings."""

from __future__ import annotations

import os
import logging
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def load_dotenv(path: Path | None = None) -> None:
    """Load simple KEY=VALUE entries without overwriting process environment."""
    env_path = path or Path(__file__).resolve().parents[1] / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if value[:1] == value[-1:] and value[:1] in ("'", '"'):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def _override_host(url: str, host: str | None, default_port: int) -> str:
    if not host:
        return url
    parsed = urlsplit(url)
    authority = parsed.netloc.rsplit("@", 1)
    credentials = authority[0] + "@" if len(authority) == 2 else ""
    try:
        port = parsed.port or default_port
    except ValueError as exc:
        raise ValueError("Configured service URL has an invalid port") from exc
    return urlunsplit((parsed.scheme, f"{credentials}{host}:{port}", parsed.path, parsed.query, parsed.fragment))


def _boolean(name: str, default: str) -> bool:
    value = os.environ.get(name, default).lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} must be a boolean")


def _validate_service_url(name: str, value: str, schemes: set[str], *, allow_sqlite: bool = False) -> None:
    parsed = urlsplit(value)
    if allow_sqlite and parsed.scheme == "sqlite" and value.startswith("sqlite:///"):
        return
    try:
        valid_port = parsed.port is None or 1 <= parsed.port <= 65535
    except ValueError:
        valid_port = False
    if parsed.scheme not in schemes or not parsed.hostname or not valid_port:
        raise ValueError(f"{name} must be a valid {', '.join(sorted(schemes))} URL")


@dataclass(frozen=True)
class Settings:
    app_name: str
    app_env: str
    debug: bool
    app_host: str
    app_port: int
    frontend_port: int
    database_url: str
    redis_url: str
    jwt_secret: str
    access_token_minutes: int
    llm_provider: str
    llm_api_key: str
    llm_model: str
    projects_dir: Path
    storage_root: Path
    logs_dir: Path
    sandbox_timeout: int
    sandbox_memory: str
    sandbox_cpus: float
    sandbox_network: bool
    sandbox_image: str
    agent_max_corrections: int
    memory_enabled: bool

    @classmethod
    def from_environment(cls) -> Settings:
        load_dotenv()
        get = os.environ.get
        secret = get("JWT_SECRET_KEY") or get("APP_SECRET_KEY", "")
        required = {
            "DATABASE_URL": get("DATABASE_URL", ""),
            "REDIS_URL": get("REDIS_URL", ""),
            "JWT_SECRET_KEY or APP_SECRET_KEY": secret,
        }
        missing = [key for key, value in required.items() if not value]
        if missing:
            raise ValueError("Missing required configuration: " + ", ".join(missing))
        app_env = get("APP_ENV", "development")
        if len(secret) < 32:
            if app_env.lower() == "production":
                raise ValueError("Signing secret must contain at least 32 characters in production")
            logging.getLogger("engineering_agent.config").warning("Signing secret is shorter than 32 characters")
        database_schemes = {"postgres", "postgresql", "postgresql+psycopg"}
        if app_env.lower() == "test":
            database_schemes.add("sqlite")
        _validate_service_url("DATABASE_URL", get("DATABASE_URL", ""), database_schemes,
                              allow_sqlite=app_env.lower() == "test")
        _validate_service_url("REDIS_URL", get("APP_REDIS_URL") or get("REDIS_URL", ""), {"redis", "rediss"})
        try:
            port = int(get("APP_PORT", "8000"))
            frontend_port = int(get("FRONTEND_PORT", "5173"))
            access_minutes = int(get("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
            sandbox_timeout = int(get("SANDBOX_TIMEOUT", "60"))
            sandbox_cpus = float(get("SANDBOX_CPU_LIMIT", "1"))
            max_corrections = int(get("AGENT_MAX_CORRECTIONS", "3"))
        except ValueError as exc:
            raise ValueError("Port, timeout, token lifetime, or CPU limit is invalid") from exc
        if not (1 <= port <= 65535 and 1 <= frontend_port <= 65535):
            raise ValueError("Application ports must be between 1 and 65535")
        if access_minutes < 1 or sandbox_timeout < 1 or sandbox_cpus <= 0 or not 0 <= max_corrections <= 10:
            raise ValueError("Token lifetime, sandbox timeout, and CPU limit must be positive; agent corrections must be 0-10")
        sandbox_image = get("SANDBOX_IMAGE", "engineering-agent-sandbox-python:0.1.0").strip()
        if not sandbox_image or len(sandbox_image) > 255 or any(char.isspace() for char in sandbox_image):
            raise ValueError("SANDBOX_IMAGE must be a non-empty container image reference")
        database_url = _override_host(get("DATABASE_URL", ""), get("APP_DATABASE_HOST"), 5432)
        redis_url = get("APP_REDIS_URL") or _override_host(get("REDIS_URL", ""), get("APP_REDIS_HOST"), 6379)
        return cls(
            app_name=get("APP_NAME", "Engineering Agent"),
            app_env=app_env,
            debug=_boolean("DEBUG", "false"),
            app_host=get("APP_HOST", "127.0.0.1"),
            app_port=port,
            frontend_port=frontend_port,
            database_url=database_url,
            redis_url=redis_url,
            jwt_secret=secret,
            access_token_minutes=access_minutes,
            llm_provider=get("LLM_PROVIDER", "local"),
            llm_api_key=get("LLM_API_KEY", ""),
            llm_model=get("LLM_MODEL", ""),
            projects_dir=Path(get("PROJECTS_DIR", "storage/projects")).resolve(),
            storage_root=Path(get("STORAGE_ROOT", "storage")).resolve(),
            logs_dir=Path(get("LOGS_DIR", "storage/logs")).resolve(),
            sandbox_timeout=sandbox_timeout,
            sandbox_memory=get("SANDBOX_MEMORY_LIMIT", "512m"),
            sandbox_cpus=sandbox_cpus,
            sandbox_network=_boolean("SANDBOX_NETWORK_ENABLED", "false"),
            sandbox_image=sandbox_image,
            agent_max_corrections=max_corrections,
            memory_enabled=_boolean("MEMORY_ENABLED", "true"),
        )


settings = Settings.from_environment()
