#!/usr/bin/env python3
import argparse
import importlib.metadata
import json
from pathlib import Path
from typing import Any, Dict


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export a version-pinned LiteLLM proxy OpenAPI document."
    )
    parser.add_argument("--output", required=True, help="Destination JSON file")
    parser.add_argument(
        "--expected-version",
        help="Fail unless the installed LiteLLM version matches this value",
    )
    return parser.parse_args()


def export_spec(output: str, expected_version: str | None = None) -> Dict[str, Any]:
    installed_version = importlib.metadata.version("litellm")
    if expected_version and installed_version != expected_version:
        raise RuntimeError(
            f"Installed LiteLLM version is {installed_version}; "
            f"expected {expected_version}"
        )

    from litellm.proxy.proxy_server import app

    spec = app.openapi()
    spec_version = str(spec.get("info", {}).get("version") or "unknown")
    if spec_version != installed_version:
        raise RuntimeError(
            f"OpenAPI info.version is {spec_version}; "
            f"installed LiteLLM version is {installed_version}"
        )

    destination = Path(output).expanduser()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(spec, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return spec


def main() -> None:
    args = parse_args()
    spec = export_spec(args.output, args.expected_version)
    print(
        f"Exported LiteLLM OpenAPI {spec['info']['version']} with "
        f"{len(spec['paths'])} paths to {args.output}"
    )


if __name__ == "__main__":
    main()
