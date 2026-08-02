import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class LiteLLMConfig:
    base_url: str
    master_key: str
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class OpenAPIConfig:
    source: str = "auto"
    url: str = "/openapi.json"
    path: Optional[str] = None
    expected_version: Optional[str] = None


def get_litellm_config() -> LiteLLMConfig:
    base_url = os.environ.get("LITELLM_URL") or os.environ.get("LITELLM_BASE_URL")
    if not base_url:
        raise ValueError("LITELLM_URL environment variable is required")

    master_key = os.environ.get("LITELLM_MASTER_KEY")
    if not master_key:
        raise ValueError("LITELLM_MASTER_KEY environment variable is required")

    timeout_raw = os.environ.get("LITELLM_TIMEOUT_SECONDS", "30")
    try:
        timeout_seconds = float(timeout_raw)
    except ValueError as exc:
        raise ValueError("LITELLM_TIMEOUT_SECONDS must be a number") from exc

    return LiteLLMConfig(
        base_url=base_url.rstrip("/"),
        master_key=master_key,
        timeout_seconds=timeout_seconds,
    )


def get_openapi_config() -> OpenAPIConfig:
    source = os.environ.get("LITELLM_OPENAPI_SOURCE", "auto").strip().lower()
    if source not in {"auto", "remote", "file"}:
        raise ValueError(
            "LITELLM_OPENAPI_SOURCE must be one of: auto, file, remote"
        )

    path = os.environ.get("LITELLM_OPENAPI_PATH") or None
    if source == "file" and not path:
        raise ValueError(
            "LITELLM_OPENAPI_PATH is required when "
            "LITELLM_OPENAPI_SOURCE=file"
        )

    url = os.environ.get("LITELLM_OPENAPI_URL", "/openapi.json").strip()
    if not url:
        raise ValueError("LITELLM_OPENAPI_URL must not be empty")

    expected_version = os.environ.get("LITELLM_OPENAPI_VERSION") or None
    return OpenAPIConfig(
        source=source,
        url=url,
        path=path,
        expected_version=expected_version,
    )
