from langchain_core.messages import HumanMessage, ToolMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command

from app.prompts.database_designer.v1 import DATABASE_DESIGNER_SYSTEM_PROMPT
from app.schema.database import DatabaseDesign, DatabaseInputs, Table, TableInput
from app.schema.error import make_agent_error
from app.schema.traffic import TrafficEstimate
from app.state.desgin_state import DesignState

from app.tools.calculator import calculator
from app.utils.error_handling import catch_agent_errors
from app.utils.invoke_strucutred import invoke_structured
from app.utils.llm_factory import llm, build_llm
from app.utils.review_feedback import revision_notice
from app.utils.timing import timed_node
from app.utils.constants import MAX_TOOL_ITERATIONS


PARTITION_ABOVE_ROWS = 100_000_000

llm = build_llm(num_ctx=16384, num_predict=6144, timeout=360, repeat_penalty=1.1)

prompt = ChatPromptTemplate.from_messages([
    ("system", DATABASE_DESIGNER_SYSTEM_PROMPT),
    ("human",
     "Clarified requirements:\n{clarified_requirements}\n\n"
     "Traffic estimates:\n{traffic_estimates}\n\n"
     "Design the database."),
])


def _key(name: str) -> str:
    """Same key for "Message", "messages" and "Messages"."""
    key = name.strip().lower().replace("_", "")
    if key.endswith("ies"):
        key = key[:-3] + "y"
    return key.rstrip("es") or key


def _unique(items: list) -> list:
    """Drop repeated names, keeping the first one."""
    seen = {}
    for item in items:
        seen.setdefault(item.name.strip().lower(), item)
    return list(seen.values())


def _short(n: float) -> str:
    for size, unit in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= size:
            return f"{n / size:.3g}{unit}"
    return f"{n:.0f}"


def _row_count(table: TableInput, traffic: TrafficEstimate) -> tuple[float, str]:
    if table.rows_basis == "per_user":
        rows = traffic.mau * table.rows
        return rows, f"~{_short(rows)} rows, grows with users"
    if table.rows_basis == "per_user_per_day":
        rows = traffic.dau * table.rows * 365
    else:
        rows = table.rows * 12
    return rows, f"~{_short(rows)} rows/year"


def build_design(inputs: DatabaseInputs, traffic: TrafficEstimate) -> DatabaseDesign:
    tables: list[Table] = []
    partitions: list[str] = []
    dropped = False  # something pointed at a table or column that doesn't exist

    for t in _unique(inputs.tables):
        columns = _unique(t.columns)
        names = {c.name.strip().lower() for c in columns}

        indexes = [i for i in _unique(t.indexes)
                   if all(c.strip().lower() in names for c in i.columns)]
        dropped |= len(indexes) < len(_unique(t.indexes))

        rows, row_text = _row_count(t, traffic)
        if rows > PARTITION_ABOVE_ROWS:
            if t.partition_key.strip().lower() in names:
                partitions.append(f"{t.name} by {t.partition_key} ({row_text})")
            else:
                partitions.append(f"{t.name}, key still to be chosen ({row_text})")
                dropped = True

        tables.append(Table(
            name=t.name, columns=columns, indexes=indexes,
            description=t.description, estimated_row_count=row_text))

    # Fix near-misses like "Message" vs "messages", drop unknown tables.
    by_key = {_key(t.name): t.name for t in tables}
    relationships = []
    for r in inputs.relationships:
        from_table = by_key.get(_key(r.from_table))
        to_table = by_key.get(_key(r.to_table))
        if from_table and to_table:
            relationships.append(r.model_copy(
                update={"from_table": from_table, "to_table": to_table}))
        else:
            dropped = True

    limit = _short(PARTITION_ABOVE_ROWS)
    return DatabaseDesign(
        database_type=inputs.database_type,
        reasoning=inputs.reasoning,
        confidence="low" if dropped else inputs.confidence,
        partitioning_strategy=(
            f"Partition tables above {limit} rows: {'; '.join(partitions)}."
            if partitions else
            f"Not needed yet, no table passes {limit} rows in the first year."
        ),
        sample_queries=inputs.sample_queries,
        tables=tables,
        relationships=relationships,
    )

@timed_node("database_designer_agent")
@catch_agent_errors("database_designer_agent")
async def database_designer_agent(state: DesignState):
    requirements = state.get('clarified_requirements')
    traffic = state.get('traffic_estimates')
    assert requirements is not None and traffic is not None

    messages = prompt.format_messages(
        clarified_requirements=requirements,
        traffic_estimates=traffic,
    )

    # On a review round, show the model the design it is being asked to fix.
    previous = state['database_design']
    notice = revision_notice(state,"database_designer_agent") 

    if previous and notice:
        messages += [
            HumanMessage(f"Your previous design:\n{previous.model_dump_json()}"),
            notice,
        ]

    # NOTE: the model designs the tables, build_design does the math and checks names
    inputs = await invoke_structured(llm, DatabaseInputs, messages)
    return Command(
        goto="supervisor",
        update={"database_design": build_design(inputs, traffic)},
    )
