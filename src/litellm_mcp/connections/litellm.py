import base64
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..configs.config import LiteLLMConfig, get_litellm_config


class LiteLLMClient:
    _instance = None

    def __init__(self):
        self.config: LiteLLMConfig = get_litellm_config()
        bearer_token = self._as_bearer_token(self.config.master_key)
        self._client = httpx.Client(
            base_url=self.config.base_url,
            timeout=self.config.timeout_seconds,
            headers={
                "Accept": "application/json",
                "Authorization": bearer_token,
                "x-litellm-api-key": bearer_token,
                "x-api-key": self.config.master_key,
            },
        )

    @classmethod
    def get_instance(cls):
        if cls._instance is None:
            cls._instance = LiteLLMClient()
        return cls._instance

    def get(
        self,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        return self.request("GET", path, params=params, headers=headers)

    def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[List[Tuple[str, Any]]] = None,
        headers: Optional[Dict[str, str]] = None,
        content: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        return self._request(
            method,
            path,
            params=params,
            json_data=json_data,
            data=data,
            files=files,
            headers=headers,
            content=content,
        )

    def _request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_data: Optional[Any] = None,
        data: Optional[Any] = None,
        files: Optional[List[Tuple[str, Any]]] = None,
        headers: Optional[Dict[str, str]] = None,
        content: Optional[bytes] = None,
    ) -> Dict[str, Any]:
        clean_params = self._clean_params(params or {})
        clean_headers = self._clean_params(headers or {})

        try:
            response = self._client.request(
                method,
                path,
                params=clean_params,
                json=json_data,
                data=data,
                files=files,
                headers=clean_headers,
                content=content,
            )
        except httpx.HTTPError as exc:
            return {
                "error": "LiteLLM request failed",
                "detail": str(exc),
                "method": method,
                "path": path,
            }

        payload = self._parse_response(response)
        if response.is_success:
            return payload

        return {
            "error": "LiteLLM returned an error",
            "status_code": response.status_code,
            "method": method,
            "path": path,
            "detail": payload,
        }

    @staticmethod
    def _as_bearer_token(key: str) -> str:
        if key.lower().startswith("bearer "):
            return key
        return f"Bearer {key}"

    @staticmethod
    def _clean_params(params: Dict[str, Any]) -> Dict[str, Any]:
        return {key: value for key, value in params.items() if value is not None}

    @staticmethod
    def _parse_response(response: httpx.Response) -> Dict[str, Any]:
        if not response.content:
            return {}

        content_type = response.headers.get("content-type", "")
        try:
            payload = response.json()
        except ValueError:
            if content_type.startswith("text/") or "html" in content_type:
                return {
                    "content_type": content_type,
                    "raw": response.text,
                }

            encoded = None
            warning = None
            if len(response.content) <= 1_000_000:
                encoded = base64.b64encode(response.content).decode("ascii")
            else:
                warning = "Binary response is larger than 1MB; content_base64 omitted."

            return {
                "content_type": content_type,
                "content_length": len(response.content),
                "content_base64": encoded,
                "warning": warning,
            }

        if isinstance(payload, dict):
            return payload

        return {"data": payload}


def get_litellm_client() -> LiteLLMClient:
    return LiteLLMClient.get_instance()
