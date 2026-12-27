import re
import json

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.api_designer.v1 import API_DESIGNER_SYSTEM_PROMPT
from app.schema.api import ApiDesign, ApiEndpoint, ApiInputs, ApiParameter, ApiResponse, EndpointInput
from app.schema.database import DatabaseDesign
from app.schema.error import make_agent_error
from app.state.desgin_state import DesignState
from app.tools.json_formatter import json_formatter
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import build_llm
from app.utils.review_feedback import revision_notice
from app.utils.table_summary import table_summary
from app.utils.timing import timed_node

BASE_PATH = "/api/v1"
# action -> HTTP method, success code
HTTP = {
    "list": ("GET", 200),
    "get": ("GET", 200),
    "create": ("POST", 201),
    "update": ("PATCH", 200),
    "delete": ("DELETE", 204),
    "action": ("POST", 200),
    "redirect": ("GET", 302),
}
ERRORS = {
    400: "A field is missing or invalid",
    401: "Not logged in",
    403: "Not the owner",
    404: "Not found",
}

llm = build_llm( repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", API_DESIGNER_SYSTEM_PROMPT),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Database tables:\n{tables}\n\n"
     "Choose the API endpoints."),
])

def _example(name: str, data_type: str):
    """A realistic value for a column, based on its type and name."""
    kind, name = data_type.lower(), name.lower()
    if "[]" in kind or "array" in kind or "list" in kind:
        return []
    if "json" in kind or "map" in kind or "object" in kind:
        return {}
    if "bool" in kind:
        return True
    if "uuid" in kind:
        return "3f2b8c1e-5d4a-4e6f-9a7b-1c2d3e4f5a6b"
    if "time" in kind or "date" in kind:
        return "2026-01-01T00:00:00Z"
    if "int" in kind or "serial" in kind:
        return 1
    if any(k in kind for k in ("float", "double", "decimal", "numeric", "real")):
        return 9.99
    if "email" in name:
        return "user@example.com"
    if "url" in name:
        return "https://example.com/page"
    return f"example {name.replace('_', ' ')}"


def _clean_path(e: EndpointInput) -> str:
    path = "/" + e.path.strip().strip("/")
    path = re.sub(r":(\w+)", r"{\1}", path)              # /posts/:id -> /posts/{id}
    path = re.sub(r"^/api(?=/|$)", "", path)
    path = re.sub(r"^/v\d+(?=/|$)", "", path) or "/"
    if e.action == "redirect":
        return path  # short links live at the root, not under /api/v1
    if e.action in ("update", "delete") and "{" not in path and "/me" not in path:
        path += "/{id}"  # must say which item
    return BASE_PATH + path


def _rate_limit(method: str, is_public: bool) -> str:
    who = "IP address" if is_public else "user"
    if method == "GET":
        return f"600 requests/min per {who}"
    return f"{10 if is_public else 60} requests/min per {who}"


def _build_endpoint(e: EndpointInput, columns: dict[str, str]) -> ApiEndpoint:
    method, success = HTTP[e.action]
    path = _clean_path(e)
    in_path = re.findall(r"{(\w+)}", path)

    # Nobody can change or delete data without logging in.
    is_public = e.access == "public" and e.action not in ("update", "delete")

    def row(names: list[str]) -> dict:
        return {n: _example(n, columns.get(n.lower(), "text")) for n in names}

    inputs = [n for n in dict.fromkeys(e.input_fields) if n not in in_path]
    if e.action in ("delete", "redirect"):
        inputs = []
    has_body = method != "GET" and bool(inputs)

    # Never send a password back.
    returned = e.output_fields or ([] if e.action == "action" else list(columns))
    outputs = row([n for n in dict.fromkeys(returned) if "password" not in n.lower()])
    if e.action == "action" and not outputs:
        success = 204

    if success == 204:
        body, meaning = "", "Done, nothing to return"
    elif e.action == "redirect":
        body, meaning = "", "Redirects to the target URL in the Location header"
    elif e.action == "list":
        body = json.dumps({"items": [outputs], "next_cursor": "abc123"}, indent=2)
        meaning = "One page of results"
    else:
        body = json.dumps(outputs, indent=2)
        meaning = "Created" if success == 201 else "Success"

    parameters = [
        ApiParameter(name=n, location="path", data_type=columns.get(n.lower(), "string"),
                     required=True, description=f"The {n.replace('_', ' ')}")
        for n in in_path
    ] + [
        ApiParameter(name=n, location="body" if has_body else "query",
                     data_type=columns.get(n.lower(), "string"),
                     required=e.action in ("create", "action"),
                     description=f"The {n.replace('_', ' ')}")
        for n in inputs
    ]
    if e.action == "list":
        parameters += [
            ApiParameter(name="cursor", location="query", data_type="string",
                         required=False, description="next_cursor from the last page"),
            ApiParameter(name="limit", location="query", data_type="integer",
                         required=False, description="Items per page, 20 by default"),
        ]

    codes = []
    if has_body:
        codes.append(400)
    if not is_public:
        codes.append(403 if e.access == "owner only" else 401)
    if in_path:
        codes.append(404)

    return ApiEndpoint(
        method=method,
        path=path,
        description=e.description,
        request_body_example=json.dumps(row(inputs), indent=2) if has_body else None,
        requires_auth=not is_public,
        rate_limit_notes=_rate_limit(method, is_public),
        source_table=e.source_table if columns else None,
        parameters=parameters,
        responses=[
            ApiResponse(status_code=success, description=meaning, example_body=body)
        ] + [
            ApiResponse(status_code=c, description=ERRORS[c],
                        example_body=json.dumps({"error": {"code": c, "message": ERRORS[c]}}))
            for c in codes[:2]
        ],
    )


# Files go straight to storage, so every media product needs this endpoint.
UPLOAD_ENDPOINT = _build_endpoint(EndpointInput(
    description="Get a signed link to upload a photo, video or file before sharing it",
    action="action",
    path="/uploads",
    source_table="none",
    access="logged in",
    input_fields=["file_name", "content_type"],
    output_fields=["upload_url", "file_url"],
), {})


def build_api(
    inputs: ApiInputs,
    database: DatabaseDesign,
    has_media: bool,
    previous: ApiDesign | None = None,
) -> ApiDesign:
    """On a review round, `previous` is kept and `inputs` only adds to it."""
    tables = {
        t.name.strip().lower(): {c.name.lower(): c.data_type for c in t.columns}
        for t in database.tables
    }

    endpoints: dict[tuple[str, str], ApiEndpoint] = {
        (e.method, e.path): e for e in (previous.endpoints if previous else [])
    }
    unknown_table = False
    for e in inputs.endpoints:
        table = e.source_table.strip().lower()
        unknown_table |= table not in tables and table != "none"
        endpoint = _build_endpoint(e, tables.get(table, {}))
        endpoints.setdefault((endpoint.method, endpoint.path), endpoint)

    if has_media and not any(
            method == "POST" and "upload" in path.lower() for method, path in endpoints):
        endpoints[(UPLOAD_ENDPOINT.method, UPLOAD_ENDPOINT.path)] = UPLOAD_ENDPOINT

    used = {(e.source_table or "").strip().lower() for e in endpoints.values()}
    unused = [t.name for t in database.tables if t.name.strip().lower() not in used]
    coverage = f" Tables without their own endpoint: {', '.join(unused)}." if unused else ""

    has_auth = any(e.requires_auth for e in endpoints.values())
    has_list = any(p.name == "cursor" for e in endpoints.values() for p in e.parameters)
    is_realtime = inputs.needs_realtime or (
        previous is not None and previous.api_style == "REST + WebSocket")

    return ApiDesign(
        api_style="REST + WebSocket" if is_realtime else "REST",
        reasoning=inputs.reasoning + coverage,
        confidence="low" if unknown_table else inputs.confidence,
        base_path=BASE_PATH,
        versioning_strategy="Version in the URL, breaking changes get a new version",
        auth_strategy=(
            "JWT bearer tokens with short-lived access tokens and refresh tokens"
            if has_auth else "no login needed"),
        pagination_strategy=(
            "cursor-based pagination with cursor and limit"
            if has_list else "no pagination needed"),
        error_format='{"error": {"code", "message"}}, any endpoint can also return 429',
        endpoints=list(endpoints.values()),
    )



@timed_node("api_designer_agent")
@catch_agent_errors("api_designer_agent")
async def api_designer_agent(state: DesignState):
    requirements = state.get('clarified_requirements')
    database = state.get('database_design')
    assert requirements is not None and database is not None

    messages = prompt.format_messages(
        clarified_requirements=requirements,
        tables=table_summary(database),
    )

    # On a review round, the model only adds what is missing. Code keeps the rest.
    notice = revision_notice(state, "api_designer_agent")
    previous = state.get("api_design") if notice else None
    if previous and notice:
        endpoints = "\n".join(
            f"- {e.method} {e.path} ({e.source_table or 'none'}): {e.description}"
            for e in previous.endpoints)
        messages += [
            HumanMessage(f"These endpoints already exist and will be kept:\n{endpoints}"),
            notice,
            HumanMessage(
                "Return only the new endpoints that are missing, usually one or two. "
                "Do not repeat the existing ones. In each description, say which "
                "missing requirement the endpoint supports."),
        ]

    # NOTE: the model picks the endpoints, build_api writes the contract
    inputs = await invoke_structured(llm, ApiInputs, messages)

    return Command(
        goto="supervisor",
        update={"api_design": build_api(
            inputs, database, requirements.involves_media_content, previous)},
    )



