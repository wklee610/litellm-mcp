import inspect
import keyword
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from fastmcp import FastMCP

from ..connections.litellm import get_litellm_client


SUPPORTED_METHODS = {"get", "post", "put", "patch", "delete", "options"}
BODY_PARAM = "request_body"
HEADERS_PARAM = "request_headers"
MAX_TOOL_NAME_LENGTH = 64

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


def register_openapi_tools(mcp: FastMCP) -> int:
    """Register one FastMCP tool per LiteLLM OpenAPI operation."""
    spec = get_litellm_client().get("/openapi.json")
    if "paths" not in spec:
        raise RuntimeError(f"Failed to load LiteLLM OpenAPI spec: {spec}")

    operations = build_operations(spec)
    OPENAPI_OPERATIONS.clear()
    OPENAPI_OPERATIONS.update({operation.tool_name: operation for operation in operations})

    mcp.tool()(list_litellm_openapi_tools)
    mcp.tool()(get_litellm_openapi_tool)

    for operation in operations:
        mcp.tool()(make_openapi_tool(operation))

    return len(operations)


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
            content_type, body_description = get_request_body_details(operation_spec)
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
                )
            )

    return operations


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

    request_body = kwargs.pop(BODY_PARAM, None)
    if operation.request_body_required and request_body is None:
        return {"error": f"Missing required parameter: {BODY_PARAM}"}

    if kwargs:
        return {"error": "Unexpected parameters", "parameters": sorted(kwargs.keys())}

    json_data = None
    data = None
    if request_body is not None:
        if operation.request_content_type and "json" not in operation.request_content_type:
            data = request_body
            headers.setdefault("Content-Type", operation.request_content_type)
        else:
            json_data = request_body

    return get_litellm_client().request(
        operation.method,
        path,
        params=query_params,
        json_data=json_data,
        data=data,
        headers=headers,
    )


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
                annotation=Any,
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
                annotation=Any,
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
        annotations[BODY_PARAM] = Any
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

    return "\n".join(line for line in lines if line is not None)


def get_request_body_details(operation_spec: Dict[str, Any]) -> Tuple[Optional[str], str]:
    request_body = operation_spec.get("requestBody") or {}
    content = request_body.get("content") or {}
    if not content:
        return None, request_body.get("description") or ""

    preferred_types = [
        "application/json",
        "application/x-www-form-urlencoded",
        "multipart/form-data",
        "text/plain",
    ]
    for content_type in preferred_types:
        if content_type in content:
            return content_type, request_body.get("description") or ""

    return next(iter(content)), request_body.get("description") or ""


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
