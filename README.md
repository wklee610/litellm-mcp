# LiteLLM MCP Server

An MCP server for LiteLLM operations. At startup it reads the LiteLLM proxy
OpenAPI document and registers one FastMCP tool per LiteLLM endpoint.

## Features

- **Full LiteLLM API coverage**: Registers GET, POST, PUT, PATCH, DELETE,
  OPTIONS, HEAD, and TRACE operations from the OpenAPI document.
- **Version-aware tools**: Tool names come from LiteLLM `operationId` values, so
  the exposed tools follow the running LiteLLM version.
- **Closed-OpenAPI support**: Loads a version-pinned local OpenAPI document when
  the proxy's `/openapi.json` endpoint is disabled.
- **Multipart uploads**: Sends file fields with a valid multipart boundary using
  base64-encoded MCP inputs.
- **Discovery helpers**: Includes tools to list/search registered LiteLLM tools
  and inspect individual endpoint mappings.
- **Environment-based config**: Reads the LiteLLM URL and master key from env vars.

## Prerequisites

- Python 3.10+
- `uv` package manager recommended
- A reachable LiteLLM proxy
- A LiteLLM master key or admin key

## Installation

```bash
uv sync
```

## Configuration

The server reads LiteLLM connection settings from environment variables. By
default it fetches `${LITELLM_URL}/openapi.json` during startup.

- `LITELLM_URL`: LiteLLM proxy base URL, for example `http://localhost:4000`.
- `LITELLM_MASTER_KEY`: LiteLLM master key or admin key.
- `LITELLM_TIMEOUT_SECONDS`: Optional request timeout in seconds. Defaults to `30`.
- `LITELLM_OPENAPI_SOURCE`: `auto` (default), `remote`, or `file`. `auto` tries
  the remote endpoint and falls back to `LITELLM_OPENAPI_PATH` when configured.
- `LITELLM_OPENAPI_URL`: OpenAPI URL or path. Defaults to `/openapi.json`.
- `LITELLM_OPENAPI_PATH`: Local OpenAPI JSON file used by `file` mode or as the
  `auto` fallback.
- `LITELLM_OPENAPI_VERSION`: Optional required `info.version`. Startup fails if
  the loaded document does not match.
- `MCP_TRANSPORT`: MCP transport, either `stdio` (default) or `http`.
- `MCP_HOST`: HTTP bind address. Defaults to `0.0.0.0`.
- `MCP_PORT`: HTTP bind port. Defaults to `8000`.
- `MCP_PATH`: Streamable HTTP endpoint path. Defaults to `/mcp`.
- `MCP_STATELESS_HTTP`: Enables stateless HTTP mode. Defaults to `false`.

### OpenAPI Source Configuration

The `LITELLM_OPENAPI_*` variables are read by the **litellm-mcp process**, not
by the LiteLLM proxy. The MCP server needs an OpenAPI document at startup to
discover endpoints, derive argument schemas, and register one MCP tool per
operation.

| Variable | Required | Purpose |
|----------|----------|---------|
| `LITELLM_OPENAPI_SOURCE` | No | Selects `auto`, `remote`, or `file`. Defaults to `auto`. |
| `LITELLM_OPENAPI_URL` | No | Overrides the remote path or URL. Defaults to `/openapi.json`. |
| `LITELLM_OPENAPI_PATH` | In `file` mode | Filesystem path visible to the MCP process. It is also the optional fallback path in `auto` mode. |
| `LITELLM_OPENAPI_VERSION` | No, but recommended for snapshots | Requires the loaded document's `info.version` to match exactly. |

The source modes behave as follows:

| Source | Behavior | Recommended use |
|--------|----------|-----------------|
| `auto` | Tries the live OpenAPI endpoint first, then uses `LITELLM_OPENAPI_PATH` if the request fails and a path was configured. | One configuration shared by development and production. |
| `remote` | Uses only the live OpenAPI endpoint and fails startup if it cannot be loaded. | Environments where the live specification must always be authoritative. |
| `file` | Reads only `LITELLM_OPENAPI_PATH`; it does not request the live OpenAPI endpoint. | Restricted environments where `/openapi.json` is disabled or must not be requested. |

`LITELLM_OPENAPI_VERSION` validates the loaded document, not the version of the
running LiteLLM proxy. Pin the LiteLLM package or container image to the same
version as the snapshot as well.

## Usage

### Running the Server

```bash
export LITELLM_URL=http://localhost:4000
export LITELLM_MASTER_KEY=sk-...
uv run litellm-mcp
```

The default transport is stdio. To expose the server through FastMCP's
Streamable HTTP transport instead:

```bash
export MCP_TRANSPORT=http
export MCP_HOST=0.0.0.0
export MCP_PORT=8000
uv run litellm-mcp
```

Clients can then connect to `http://localhost:8000/mcp`.

### Running with `/openapi.json` Disabled

#### Swagger UI and OpenAPI JSON Are Different

LiteLLM controls its documentation UI and machine-readable OpenAPI document
separately:

- `NO_DOCS=True` disables the Swagger UI. It does not, by itself, disable
  `/openapi.json`.
- `NO_REDOC=True` disables ReDoc. It does not, by itself, disable
  `/openapi.json`.
- `NO_OPENAPI=True` disables the OpenAPI JSON route. A reverse proxy or network
  policy can also block that route independently.

If only Swagger UI or ReDoc is disabled and `/openapi.json` remains reachable,
the default `LITELLM_OPENAPI_SOURCE=auto` continues to work without a snapshot.
Use a snapshot when the OpenAPI JSON route itself is unavailable or policy
forbids requesting it.

#### 1. Generate a Version-Pinned Snapshot

Generate the document from the exact LiteLLM release deployed in production.
The exporter checks both the installed package version and OpenAPI
`info.version`. For LiteLLM 1.94.0, run this from the repository root:

```bash
mkdir -p openapi

LITELLM_MASTER_KEY=sk-schema-export \
LITELLM_LOCAL_MODEL_COST_MAP=True \
uv run --with 'litellm[proxy]==1.94.0' \
  python scripts/export_openapi.py \
  --expected-version 1.94.0 \
  --output openapi/litellm-1.94.0.json
```

`sk-schema-export` is a placeholder needed while importing the LiteLLM proxy;
the export does not send an LLM request. `LITELLM_LOCAL_MODEL_COST_MAP=True`
keeps schema generation independent of a remote model-cost-map download.

Regenerate the snapshot whenever the deployed LiteLLM version changes. Review
and distribute the JSON as a build artifact; do not generate it dynamically in
a production MCP container.

#### 2. Run litellm-mcp Directly

For a local process, `LITELLM_OPENAPI_PATH` must be a path on the host:

```bash
export LITELLM_URL=http://localhost:4000
export LITELLM_MASTER_KEY=sk-...
export LITELLM_OPENAPI_SOURCE=file
export LITELLM_OPENAPI_PATH="$PWD/openapi/litellm-1.94.0.json"
export LITELLM_OPENAPI_VERSION=1.94.0
uv run litellm-mcp
```

`file` mode is deterministic and does not attempt `/openapi.json`. To prefer
the live document and use the same file only as a fallback, change the source
to `auto`:

```bash
export LITELLM_OPENAPI_SOURCE=auto
```

Startup fails with a clear error when the file is missing, is not valid OpenAPI,
or has an `info.version` different from `LITELLM_OPENAPI_VERSION`.

### Using Docker

```bash
docker build -t litellm-mcp .
docker run -i --rm \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sk-... \
  litellm-mcp
```

For Streamable HTTP:

```bash
docker run --rm -p 8000:8000 \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sk-... \
  -e MCP_TRANSPORT=http \
  litellm-mcp
```

For a proxy with OpenAPI disabled, mount the snapshot read-only:

```bash
docker run --rm -p 8000:8000 \
  -v ./litellm-1.94.0-openapi.json:/app/specs/openapi.json:ro \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sk-... \
  -e LITELLM_OPENAPI_SOURCE=file \
  -e LITELLM_OPENAPI_PATH=/app/specs/openapi.json \
  -e LITELLM_OPENAPI_VERSION=1.94.0 \
  -e MCP_TRANSPORT=http \
  litellm-mcp
```

The path assigned to `LITELLM_OPENAPI_PATH` above is the path **inside the MCP
container**. The left side of `-v` is the host path and the right side is the
container path.

For Docker Compose, configure `NO_OPENAPI` on the LiteLLM service and the
`LITELLM_OPENAPI_*` variables plus the read-only snapshot mount on the MCP
service:

```yaml
services:
  litellm:
    image: litellm/litellm:v1.94.0
    environment:
      LITELLM_MASTER_KEY: ${LITELLM_MASTER_KEY}
      NO_OPENAPI: "true"

  mcp:
    build:
      context: .
    depends_on:
      - litellm
    environment:
      LITELLM_URL: http://litellm:4000
      LITELLM_MASTER_KEY: ${LITELLM_MASTER_KEY}
      LITELLM_OPENAPI_SOURCE: file
      LITELLM_OPENAPI_PATH: /app/specs/litellm-1.94.0.json
      LITELLM_OPENAPI_VERSION: "1.94.0"
      MCP_TRANSPORT: http
      MCP_HOST: 0.0.0.0
      MCP_PORT: "8000"
    volumes:
      - ./openapi/litellm-1.94.0.json:/app/specs/litellm-1.94.0.json:ro
    ports:
      - "8000:8000"
```

Do not pair a 1.94.0 snapshot with a different LiteLLM package or image, such
as 1.90.3. The MCP server can validate the snapshot version but cannot prove
the version of a live proxy whose discovery endpoint is disabled.

#### Verifying a Closed-OpenAPI Deployment

After startup, verify that the proxy specification is closed and that the MCP
server loaded the mounted fallback:

```bash
# Expected: 404 from LiteLLM when NO_OPENAPI=true
curl -i http://localhost:4000/openapi.json

# Expected MCP log messages include the loaded version and operation count
docker compose logs mcp
```

For LiteLLM 1.94.0, the unfiltered specification contains 539 paths and 739
operations. litellm-mcp registers those 739 endpoint tools plus two discovery
helpers. The exact count can differ for another LiteLLM version.

### Claude Desktop Configuration

```json
{
  "mcpServers": {
    "litellm": {
      "command": "<uv PATH>",
      "args": [
        "--directory",
        "<litellm-mcp PATH>",
        "run",
        "litellm-mcp"
      ],
      "env": {
        "LITELLM_URL": "http://localhost:4000",
        "LITELLM_MASTER_KEY": "sk-..."
      }
    }
  }
}
```

## Tool Names

Tool names are generated from LiteLLM OpenAPI `operationId` values and are
limited to 64 characters. A numeric suffix is added within that limit when
shortening produces a duplicate name.

Examples from LiteLLM v1.94.0:

| LiteLLM Endpoint | MCP Tool |
|------------------|----------|
| `GET /health/readiness` | `health_readiness_health_readiness_get` |
| `GET /key/list` | `list_keys_key_list_get` |
| `GET /key/info` | `info_key_fn_key_info_get` |
| `GET /spend/logs/v2` | `ui_view_spend_logs_spend_logs_v2_get` |
| `POST /chat/completions` | `chat_completion_chat_completions_post` |

Two helper tools are always registered:

- `list_litellm_openapi_tools`: Search/list dynamically registered endpoint tools.
- `get_litellm_openapi_tool`: Show the HTTP method, path, and parameter mapping
  for one endpoint tool.

## Multipart File Inputs

For multipart endpoints such as `POST /audio/transcriptions`, represent every
file field as a base64 object inside `request_body`:

```json
{
  "request_body": {
    "file": {
      "filename": "audio.mp3",
      "content_base64": "<base64 data>",
      "content_type": "audio/mpeg"
    }
  }
}
```

Non-file fields remain ordinary JSON values. The server generates the multipart
boundary and Content-Type header; callers should not supply either manually.

## Streaming Semantics

`MCP_TRANSPORT=http` uses FastMCP Streamable HTTP with SSE-capable MCP responses.
Individual LiteLLM endpoint responses are currently returned as one completed
MCP tool result. In particular, an upstream LiteLLM `stream=true` response is
not forwarded chunk-by-chunk as partial tool output.

## Project Structure

```text
src/litellm_mcp/
├── configs/       # Environment configuration
├── connections/   # LiteLLM HTTP client singleton
├── tools/         # OpenAPI-driven FastMCP tool registration
└── main.py        # Entry point and tool registration
```

`scripts/export_openapi.py` exports a local, version-pinned fallback document.

## Security Notes

`LITELLM_MASTER_KEY` can read and mutate sensitive LiteLLM state. Because this
server exposes every LiteLLM endpoint in the running proxy, including mutating
admin endpoints, prefer running it locally or in a trusted network.
