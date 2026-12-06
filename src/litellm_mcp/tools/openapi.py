import base64
import binascii
import inspect
import json
import keyword
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from fastmcp import FastMCP

from ..configs.config import OpenAPIConfig, get_openapi_config
from ..connections.litellm import get_litellm_client


SUPPORTED_METHODS = {
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "options",
    "head",
    "trace",
}
BODY_PARAM = "request_body"
HEADERS_PARAM = "request_headers"
MAX_TOOL_NAME_LENGTH = 64
MULTIPART_CONTENT_TYPE = "multipart/form-data"
MCP_STREAMABLE_PATHS = {
    "/mcp",
    "/mcp/proxy",
    "/toolset/{toolset_name}/mcp",
    "/{mcp_server_name}/mcp",
}
MCP_REST_CALL_PATH = "/mcp-rest/tools/call"

logger = logging.getLogger(__name__)

OPENAPI_OPERATIONS: Dict[str, "OpenAPIOperation"] = {}


@dataclass(frozen=True)
class OpenAPIParameter:
    original_name: str
    safe_name: str
    location: str
    required: bool
    annotation: Any
    description: str


@dataclass(frozen=True)
class OpenAPIOperation:
    tool_name: str
    operation_id: str
    method: str
    path: str
    summary: str
    description: str
    parameters: Tuple[OpenAPIParameter, ...]
    request_body_required: bool
    request_content_type: Optional[str]
    request_body_description: str
    request_body_schema: Dict[str, Any]
    multipart_file_fields: Tuple[str, ...]


def register_openapi_tools(mcp: FastMCP) -> int:
    """Register one FastMCP tool per LiteLLM OpenAPI operation."""
    spec = load_openapi_spec()

    operations = build_operations(spec)
    OPENAPI_OPERATIONS.clear()
    OPENAPI_OPERATIONS.update({operation.tool_name: operation for operation in operations})

    mcp.tool()(list_litellm_openapi_tools)
    mcp.tool()(get_litellm_openapi_tool)

    for operation in operations:
        mcp.tool()(make_openapi_tool(operation))

    return len(operations)


def load_openapi_spec(
    config: Optional[OpenAPIConfig] = None,
) -> Dict[str, Any]:
    config = config or get_openapi_config()
    remote_error: Optional[Exception] = None

    if config.source in {"auto", "remote"}:
        try:
            spec = get_litellm_client().get(config.url)
            validated = validate_openapi_spec(spec, config, f"remote URL {config.url}")
            logger.info(
                "Loaded LiteLLM OpenAPI %s from %s",
                get_openapi_version(validated),
                config.url,
            )
            return validated
        except (OSError, RuntimeError, ValueError) as exc:
            remote_error = exc
            if config.source == "remote":
                raise RuntimeError(f"Failed to load remote OpenAPI spec: {exc}") from exc

    if config.source in {"auto", "file"} and config.path:
        if remote_error is not None:
            logger.warning(
                "Remote OpenAPI spec is unavailable (%s); falling back to %s",
                remote_error,
                config.path,
            )
        return load_openapi_file(config.path, config)

    detail = f": {remote_error}" if remote_error is not None else ""
    raise RuntimeError(
        "Failed to load LiteLLM OpenAPI spec"
        f"{detail}. Set LITELLM_OPENAPI_PATH to a version-pinned spec or "
        "set LITELLM_OPENAPI_SOURCE=file."
    )


def load_openapi_file(path: str, config: OpenAPIConfig) -> Dict[str, Any]:
    spec_path = Path(path).expanduser()
    try:
        with spec_path.open("r", encoding="utf-8") as spec_file:
            spec = json.load(spec_file)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Failed to read OpenAPI spec file {spec_path}: {exc}") from exc

    validated = validate_openapi_spec(spec, config, f"file {spec_path}")
    logger.info(
        "Loaded LiteLLM OpenAPI %s from %s",
        get_openapi_version(validated),
        spec_path,
    )
    return validated


def validate_openapi_spec(
    spec: Any,
    config: OpenAPIConfig,
    source: str,
) -> Dict[str, Any]:
    if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict):
        raise RuntimeError(f"{source} did not return a valid OpenAPI document: {spec}")

    version = get_openapi_version(spec)
    if config.expected_version and version != config.expected_version:
        raise RuntimeError(
            f"OpenAPI version mismatch for {source}: expected "
            f"{config.expected_version}, got {version}"
        )
    return spec


def get_openapi_version(spec: Dict[str, Any]) -> str:
    return str(spec.get("info", {}).get("version") or "unknown")


def list_litellm_openapi_tools(
    search: Optional[str] = None,
    method: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, Any]:
    """List dynamically registered LiteLLM OpenAPI MCP tools."""
    method_filter = method.upper() if method else None
    search_term = search.lower() if search else None

    items = []
    for operation in OPENAPI_OPERATIONS.values():
        haystack = " ".join(
            [
                operation.tool_name,
                operation.method,
                operation.path,
                operation.summary,
                operation.description,
            ]
        ).lower()
        if method_filter and operation.method != method_filter:
            continue
        if search_term and search_term not in haystack:
            continue
        items.append(
            {
                "tool_name": operation.tool_name,
                "method": operation.method,
                "path": operation.path,
                "summary": operation.summary,
            }
        )

    return {
        "count": len(items),
        "limit": limit,
        "tools": items[:limit],
    }


def get_litellm_openapi_tool(tool_name: str) -> Dict[str, Any]:
    """Describe a dynamically registered LiteLLM OpenAPI MCP tool."""
    operation = OPENAPI_OPERATIONS.get(tool_name)
    if operation is None:
        return {"error": f"Unknown LiteLLM OpenAPI tool: {tool_name}"}

    return {
        "tool_name": operation.tool_name,
        "operation_id": operation.operation_id,
        "method": operation.method,
        "path": operation.path,
        "summary": operation.summary,
        "description": operation.description,
        "request_content_type": operation.request_content_type,
        "request_body_required": operation.request_body_required,
        "request_body_schema": operation.request_body_schema,
        "multipart_file_fields": list(operation.multipart_file_fields),
        "parameters": [
            {
                "name": parameter.safe_name,
                "original_name": parameter.original_name,
                "location": parameter.location,
                "required": parameter.required,
                "description": parameter.description,
            }
            for parameter in operation.parameters
        ],
    }


def build_operations(spec: Dict[str, Any]) -> List[OpenAPIOperation]:
    operations: List[OpenAPIOperation] = []
    used_tool_names = set()

    for path, path_item in spec.get("paths", {}).items():
        path_parameters = path_item.get("parameters", [])
        for method, operation_spec in path_item.items():
            if method.lower() not in SUPPORTED_METHODS or not isinstance(operation_spec, dict):
                continue
            # LiteLLM documents WebSocket handshakes as GETs returning only 101.
            if (
                method.lower() == "get"
                and "WebSocket" in operation_spec.get("tags", [])
                and set(operation_spec.get("responses", {})) == {"101"}
            ):
                continue

            if method.lower() == "post" and "requestBody" not in operation_spec:
                operation_spec = with_mcp_request_body(path, operation_spec)

            operation_id = operation_spec.get("operationId") or operation_name(method, path)
            tool_name = unique_name(
                safe_identifier(operation_id),
                used_tool_names,
                max_length=MAX_TOOL_NAME_LENGTH,
            )
            used_tool_names.add(tool_name)
            parameters = build_parameters(
                path_parameters + operation_spec.get("parameters", [])
            )
            content_type, body_description, body_schema = get_request_body_details(
                operation_spec,
                spec,
            )
            operations.append(
                OpenAPIOperation(
                    tool_name=tool_name,
                    operation_id=operation_id,
                    method=method.upper(),
                    path=path,
                    summary=operation_spec.get("summary") or "",
                    description=operation_spec.get("description") or "",
                    parameters=tuple(parameters),
                    request_body_required=bool(
                        operation_spec.get("requestBody", {}).get("required", False)
                    ),
                    request_content_type=content_type,
                    request_body_description=body_description,
                    request_body_schema=body_schema,
                    multipart_file_fields=get_multipart_file_fields(body_schema),
                )
            )

    return operations


def with_mcp_request_body(path: str, operation_spec: Dict[str, Any]) -> Dict[str, Any]:
    # These handlers read the ASGI request directly, so FastAPI omits their body.
    required = True
    if path in MCP_STREAMABLE_PATHS:
        schema = {
            "type": "object",
            "required": ["jsonrpc"],
            "properties": {"jsonrpc": {"type": "string", "const": "2.0"}},
        }
        description = "Send one JSON-RPC 2.0 message in request_body."
    elif path == MCP_REST_CALL_PATH:
        schema = {
            "type": "object",
            "required": ["name"],
            "properties": {
                "name": {"type": "string"},
                "arguments": {"type": "object"},
                "server_id": {"type": "string"},
            },
        }
        description = (
            "Pass the tool name, server_id and arguments in request_body. "
            "Virtual tools may omit server_id."
        )
    elif path in {"/register", "/{mcp_server_name}/register"}:
        schema = {"type": "object"}
        description = "Optional OAuth client metadata, including client_name and redirect_uris."
        required = False
    else:
        return operation_spec
    return {
        **operation_spec,
        "requestBody": {
            "required": required,
            "description": description,
            "content": {"application/json": {"schema": schema}},
        },
    }


def build_parameters(raw_parameters: List[Dict[str, Any]]) -> List[OpenAPIParameter]:
    parameters: List[OpenAPIParameter] = []
    used_names = {BODY_PARAM, HEADERS_PARAM}

    for raw_parameter in raw_parameters:
        if not isinstance(raw_parameter, dict):
            continue

        original_name = raw_parameter.get("name")
        location = raw_parameter.get("in")
        if not original_name or location not in {"path", "query", "header", "cookie"}:
            continue

        safe_name = unique_name(safe_identifier(original_name), used_names)
        used_names.add(safe_name)
        schema = raw_parameter.get("schema") or {}
        parameters.append(
            OpenAPIParameter(
                original_name=original_name,
                safe_name=safe_name,
                location=location,
                required=bool(raw_parameter.get("required", False)),
                annotation=schema_to_annotation(schema),
                description=raw_parameter.get("description") or "",
            )
        )

    return parameters


def make_openapi_tool(operation: OpenAPIOperation):
    def litellm_openapi_tool(**kwargs):
        return call_openapi_operation(operation, kwargs)

    litellm_openapi_tool.__name__ = operation.tool_name
    litellm_openapi_tool.__qualname__ = operation.tool_name
    litellm_openapi_tool.__doc__ = build_tool_doc(operation)
    litellm_openapi_tool.__signature__ = build_tool_signature(operation)
    litellm_openapi_tool.__annotations__ = build_tool_annotations(operation)
    return litellm_openapi_tool


def call_openapi_operation(
    operation: OpenAPIOperation,
    kwargs: Dict[str, Any],
) -> Dict[str, Any]:
    path = operation.path
    query_params: Dict[str, Any] = {}
    headers: Dict[str, str] = {}
    cookies: Dict[str, str] = {}

    for parameter in operation.parameters:
        value = kwargs.pop(parameter.safe_name, None)
        if value is None:
            if parameter.required:
                return {"error": f"Missing required parameter: {parameter.safe_name}"}
            continue

        if parameter.location == "path":
            path = path.replace(
                "{" + parameter.original_name + "}",
                quote(str(value), safe=""),
            )
        elif parameter.location == "query":
            query_params[parameter.original_name] = value
        elif parameter.location == "header":
            headers[parameter.original_name] = str(value)
        elif parameter.location == "cookie":
            cookies[parameter.original_name] = str(value)

    if cookies:
        headers["Cookie"] = "; ".join(f"{key}={value}" for key, value in cookies.items())

    request_headers = kwargs.pop(HEADERS_PARAM, None)
    if request_headers:
        headers.update({str(key): str(value) for key, value in request_headers.items()})

    if operation.method == "POST" and operation.path in MCP_STREAMABLE_PATHS:
        if not any(name.lower() == "accept" for name in headers):
            headers["Accept"] = "application/json, text/event-stream"

    request_body = kwargs.pop(BODY_PARAM, None)
    if operation.request_body_required and request_body is None:
        return {"error": f"Missing required parameter: {BODY_PARAM}"}

    if kwargs:
        return {"error": "Unexpected parameters", "parameters": sorted(kwargs.keys())}

    json_data = None
    data = None
    files = None
    content = None
    if request_body is not None:
        if operation.request_content_type == MULTIPART_CONTENT_TYPE:
            try:
                files = build_multipart_files(
                    request_body,
                    operation.multipart_file_fields,
                )
            except ValueError as exc:
                return {
                    "error": "Invalid multipart request body",
                    "detail": str(exc),
                }
        elif operation.request_content_type == "application/x-www-form-urlencoded":
            data = request_body
        elif operation.request_content_type and "json" not in operation.request_content_type:
            if operation.request_body_schema.get("format") == "binary":
                if not isinstance(request_body, str):
                    return {"error": "Binary request_body must be a base64 string"}
                try:
                    content = base64.b64decode(request_body, validate=True)
                except (ValueError, binascii.Error):
                    return {"error": "Invalid base64 string in binary request_body"}
            elif operation.request_content_type == "application/sdp":
                if not isinstance(request_body, str):
                    return {"error": "SDP request_body must be a string"}
                content = request_body.encode("utf-8")
            else:
                data = request_body
            if not any(key.lower() == "content-type" for key in headers):
                headers["Content-Type"] = operation.request_content_type
        else:
            json_data = request_body

    return get_litellm_client().request(
        operation.method,
        path,
        params=query_params,
        json_data=json_data,
        data=data,
        files=files,
        headers=headers,
        content=content,
    )


def build_multipart_files(
    request_body: Any,
    file_fields: Tuple[str, ...] = (),
) -> List[Tuple[str, Any]]:
    if not isinstance(request_body, dict):
        raise ValueError("multipart request_body must be an object")

    multipart_fields: List[Tuple[str, Any]] = []
    for field_name, raw_value in request_body.items():
        values = raw_value if isinstance(raw_value, list) else [raw_value]
        for value in values:
            if value is None:
                continue
            if field_name in file_fields or is_multipart_file(value):
                multipart_fields.append(
                    (field_name, decode_multipart_file(field_name, value))
                )
            else:
                multipart_fields.append((field_name, (None, encode_form_value(value))))

    return multipart_fields


def is_multipart_file(value: Any) -> bool:
    return isinstance(value, dict) and "content_base64" in value


def decode_multipart_file(field_name: str, value: Any) -> Tuple[str, bytes, str]:
    if not is_multipart_file(value):
        raise ValueError(
            f"multipart file field '{field_name}' must be an object containing "
            "filename and content_base64"
        )

    encoded = value.get("content_base64")
    if not isinstance(encoded, str):
        raise ValueError(
            f"multipart file field '{field_name}'.content_base64 must be a string"
        )

    try:
        content = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(
            f"multipart file field '{field_name}' contains invalid base64"
        ) from exc

    filename = value.get("filename") or field_name
    content_type = value.get("content_type") or "application/octet-stream"
    if not isinstance(filename, str) or not isinstance(content_type, str):
        raise ValueError(
            f"multipart file field '{field_name}' filename and content_type "
            "must be strings"
        )
    return filename, content, content_type


def encode_form_value(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list, bool)):
        return json.dumps(value, separators=(",", ":"))
    return str(value)


def build_tool_signature(operation: OpenAPIOperation) -> inspect.Signature:
    parameters = []
    required_params = [parameter for parameter in operation.parameters if parameter.required]
    optional_params = [parameter for parameter in operation.parameters if not parameter.required]

    for parameter in required_params:
        parameters.append(make_signature_parameter(parameter, inspect.Parameter.empty))

    if operation.request_content_type and operation.request_body_required:
        parameters.append(
            inspect.Parameter(
                BODY_PARAM,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty,
                annotation=request_body_annotation(operation),
            )
        )

    for parameter in optional_params:
        parameters.append(make_signature_parameter(parameter, None))

    if operation.request_content_type and not operation.request_body_required:
        parameters.append(
            inspect.Parameter(
                BODY_PARAM,
                inspect.Parameter.KEYWORD_ONLY,
                default=None,
                annotation=request_body_annotation(operation),
            )
        )

    parameters.append(
        inspect.Parameter(
            HEADERS_PARAM,
            inspect.Parameter.KEYWORD_ONLY,
            default=None,
            annotation=Optional[Dict[str, str]],
        )
    )

    return inspect.Signature(parameters, return_annotation=Dict[str, Any])


def make_signature_parameter(
    parameter: OpenAPIParameter,
    default: Any,
) -> inspect.Parameter:
    return inspect.Parameter(
        parameter.safe_name,
        inspect.Parameter.KEYWORD_ONLY,
        default=default,
        annotation=parameter.annotation,
    )


def build_tool_annotations(operation: OpenAPIOperation) -> Dict[str, Any]:
    annotations = {
        parameter.safe_name: parameter.annotation for parameter in operation.parameters
    }
    if operation.request_content_type:
        annotations[BODY_PARAM] = request_body_annotation(operation)
    annotations[HEADERS_PARAM] = Optional[Dict[str, str]]
    annotations["return"] = Dict[str, Any]
    return annotations


def build_tool_doc(operation: OpenAPIOperation) -> str:
    lines = [
        f"{operation.method} {operation.path}",
        "",
        operation.summary or "Call a LiteLLM endpoint.",
    ]

    if operation.description:
        lines.extend(["", strip_markdown_code_blocks(operation.description)])

    if operation.request_content_type:
        lines.extend(
            [
                "",
                f"Request body content type: {operation.request_content_type}.",
            ]
        )
        if operation.request_body_description:
            lines.append(operation.request_body_description)
        if operation.request_body_schema.get("format") == "binary":
            lines.append("Pass the binary request_body as a base64-encoded string.")

    if operation.multipart_file_fields:
        fields = ", ".join(operation.multipart_file_fields)
        lines.extend(
            [
                "",
                f"Multipart file fields: {fields}.",
                "Encode each file as an object with filename, content_base64, "
                "and optional content_type.",
            ]
        )

    return "\n".join(line for line in lines if line is not None)


def get_request_body_details(
    operation_spec: Dict[str, Any],
    spec: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[str], str, Dict[str, Any]]:
    request_body = operation_spec.get("requestBody") or {}
    content = request_body.get("content") or {}
    if not content:
        return None, request_body.get("description") or "", {}

    preferred_types = [
        "application/json",
        "application/x-www-form-urlencoded",
        "multipart/form-data",
        "text/plain",
    ]
    for content_type in preferred_types:
        if content_type in content:
            schema = resolve_schema(content[content_type].get("schema") or {}, spec)
            return content_type, request_body.get("description") or "", schema

    content_type = next(iter(content))
    schema = resolve_schema(content[content_type].get("schema") or {}, spec)
    return content_type, request_body.get("description") or "", schema


def resolve_schema(
    schema: Dict[str, Any],
    spec: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    reference = schema.get("$ref")
    if not reference or spec is None or not reference.startswith("#/"):
        return schema

    resolved: Any = spec
    try:
        for part in reference[2:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            resolved = resolved[key]
    except (KeyError, TypeError):
        return schema
    return resolved if isinstance(resolved, dict) else schema


def get_multipart_file_fields(schema: Dict[str, Any]) -> Tuple[str, ...]:
    properties = schema.get("properties") or {}
    return tuple(
        name
        for name, property_schema in properties.items()
        if isinstance(property_schema, dict) and is_binary_schema(property_schema)
    )


def is_binary_schema(schema: Dict[str, Any]) -> bool:
    if schema.get("format") == "binary" or schema.get("contentMediaType"):
        return True
    items = schema.get("items")
    if isinstance(items, dict) and is_binary_schema(items):
        return True
    for variant_key in ("anyOf", "oneOf", "allOf"):
        variants = schema.get(variant_key) or []
        if any(
            isinstance(variant, dict) and is_binary_schema(variant)
            for variant in variants
        ):
            return True
    return False


def request_body_annotation(operation: OpenAPIOperation) -> Any:
    if operation.request_content_type == MULTIPART_CONTENT_TYPE:
        return Dict[str, Any]
    if (
        operation.request_body_schema.get("format") == "binary"
        or operation.request_content_type == "application/sdp"
    ):
        return str
    return Any


def schema_to_annotation(schema: Dict[str, Any]) -> Any:
    if "anyOf" in schema:
        return Any

    schema_type = schema.get("type")
    if schema_type == "integer":
        return int
    if schema_type == "number":
        return float
    if schema_type == "boolean":
        return bool
    if schema_type == "array":
        return List[Any]
    if schema_type == "object":
        return Dict[str, Any]
    return str


def operation_name(method: str, path: str) -> str:
    name = re.sub(r"[^0-9a-zA-Z]+", "_", path).strip("_")
    return f"{method.lower()}_{name}"


def safe_identifier(value: str) -> str:
    identifier = re.sub(r"\W", "_", value)
    identifier = re.sub(r"_+", "_", identifier).strip("_")
    if not identifier:
        identifier = "tool"
    if identifier[0].isdigit():
        identifier = f"tool_{identifier}"
    if keyword.iskeyword(identifier):
        identifier = f"{identifier}_"
    return identifier


def unique_name(
    base_name: str,
    used_names: set,
    max_length: Optional[int] = None,
) -> str:
    if max_length is not None and max_length < 1:
        raise ValueError("max_length must be greater than zero")

    candidate = base_name[:max_length]
    if candidate not in used_names:
        return candidate

    index = 2
    while True:
        suffix = f"_{index}"
        if max_length is not None:
            if len(suffix) >= max_length:
                raise ValueError("max_length is too small for a unique name")
            candidate = f"{base_name[:max_length - len(suffix)]}{suffix}"
        else:
            candidate = f"{base_name}{suffix}"

        if candidate not in used_names:
            return candidate
        index += 1


def strip_markdown_code_blocks(value: str) -> str:
    # Keep tool descriptions compact; clients do not need long embedded curl examples.
    return re.sub(r"```.*?```", "", value, flags=re.DOTALL).strip()
