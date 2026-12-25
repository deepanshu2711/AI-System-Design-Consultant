from typing import TypedDict, cast

from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langgraph.types import Command
from pydantic import ValidationError

from app.prompts.requirement_analyzer.v1 import FEW_SHOT_EXAMPLES, REQUIREMENT_ANALYZER_SYSTEM_PROMPT
from app.schema.requirements import RequirementSpec
from app.state.desgin_state import DesignState
from app.utils.error_handling import catch_agent_errors
from app.utils.llm_factory import build_llm, llm
from app.utils.timing import timed_node

parser = PydanticOutputParser(pydantic_object=RequirementSpec)

class StructuredResult(TypedDict):
    raw: BaseMessage
    parsed: RequirementSpec | None
    parsing_error: BaseException | None

MAX_ATTEMPTS = 2
llm = build_llm(repeat_penalty=1.1)
structured_llm = llm.with_structured_output(RequirementSpec,include_raw=True)

requirement_analyzer_prompt = ChatPromptTemplate.from_messages([
    ("system", REQUIREMENT_ANALYZER_SYSTEM_PROMPT + FEW_SHOT_EXAMPLES),
    ("human",
        "User query: \"{user_query}\"\n\n"
        "User clarifications (if any): {user_clarifications}\n\n"
        "Produce the requirement specification as JSON matching the schema."
     ),
])

def _describe_error(error: BaseException | None) -> str:
    cause = error.__cause__ if error else None
    if isinstance(cause, ValidationError):
        return "\n".join(
            f"- {'.'.join(map(str, e['loc']))}: {e['msg']}" for e in cause.errors()
        )
    return "- Output was not valid JSON for the schema."


@timed_node("requirement_analyzer_agent")
@catch_agent_errors("requirement_analyzer_agent")
async def requirement_analyzer_agent(state: DesignState):
    messages = requirement_analyzer_prompt.format_messages(
        user_query=state['user_query'],
        user_clarifications=state['user_clarifications'] or "None provided"
    )

    problems = ''
    for _ in range(MAX_ATTEMPTS):
        #cast does nothing at runtime. It only tells the type checker to treat the value as this type.
        result = cast(StructuredResult,await structured_llm.ainvoke(messages)) 

        if result['parsed'] is not None:
            return Command(
                goto="supervisor",
                update={'clarified_requirements': result['parsed']}
            )
        problems = _describe_error(result['parsing_error'])
        messages = messages + [
            result['raw'],
            HumanMessage(
                "Your JSON was rejected:\n"
                f"{problems}\n\n"
                "Fix only these problems, keep everything else the same, "
                "and return the full corrected JSON."
            ),
        ]

    raise ValueError(f"Invalid RequirementSpec after {MAX_ATTEMPTS} attempts:\n{problems}")



#FIXED
#The prompt and schema disagree, and this can kill a whole run. The prompt says to list every assumption, but the schema has max_length=5. When I returned 6 assumptions, the node failed 3 times and raised, which main.py turns into a 502. The prompt also never mentions the caps of 8 functional and 6 non-functional requirements.
#Retries repeat the same mistake. All 3 attempts sent an identical prompt, and at temperature=0 you'll mostly get the same bad output back. Validation errors need to go back to the model inside the node. RetryPolicy should only cover network failures.
#It still parses free text. Move it to with_structured_output, as you did for the clarifying agent. Also lower repeat_penalty from the default 1.3 to 1.1, because 1.3 penalises the repetition that JSON and "Users can..." lines need.
#The Uber example is mislabelled. It has involves_media_content: true, which breaks your own rule 7. That can teach the model to run the CDN and storage agents when they aren't needed, adding to the slow report generation.



