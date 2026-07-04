import os
from dataclasses import dataclass


@dataclass(frozen=True)
class LiteLLMConfig:
    base_url: str
    master_key: str
    timeout_seconds: float = 30.0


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
