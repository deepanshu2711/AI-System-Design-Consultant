from typing import TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage
from pydantic import BaseModel, ValidationError

T = TypeVar("T",bound=BaseModel)


def _describe_error(error: BaseException | None) -> str:
    cause = error.__cause__ if error else None
    if isinstance(cause, ValidationError):
        return "\n".join(
            f"- {'.'.join(map(str, e['loc'])) or 'output'}: {e['msg']}"
            for e in cause.errors()
        )
    return "- Output was not valid JSON for the schema."

async def invoke_structured(
    llm:BaseChatModel,
    schema: type[T],
    messages : list[BaseMessage],
    max_attempts :int =2
):
    """Get schema from model and show it its own errors if it gets it wrong"""
    sttuctured_llm = llm.with_structured_output(schema,include_raw=True)
    problems = ""
    for _ in range(max_attempts):
        result = await sttuctured_llm.ainvoke(messages)
        assert isinstance(result,dict) 

        if isinstance(result['parsed'],schema):
            return result['parsed']
         
        problems = _describe_error(result['parsing_error'])
        messages = messages + [
            result["raw"],
            HumanMessage(
                f"Your JSON was rejected:\n{problems}\n\n"
                "Fix only these problems, keep everything else the same, "
                "and return the full corrected JSON."
            ),
        ]
    raise ValueError(
        f"Invalid {schema.__name__} after {max_attempts} attempts:\n{problems}")
