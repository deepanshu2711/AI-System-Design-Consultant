import asyncio
from enum import Enum
from typing import Literal

from pydantic import BaseModel

from app.prompts.guardrails.v1 import SCOPE_PROMPT

class BlockCode(str, Enum):
    EMPTY = "empty"
    TOO_LONG = "too_long"
    INJECTION = "injection"
    OFF_TOPIC = "off_topic"

MESSAGES = {
    BlockCode.INJECTION: "I can only help with system design requests.",
    BlockCode.OFF_TOPIC: "Please describe a system to design, e.g. 'Design a URL shortener'.",
}


class ScopeCheck(BaseModel):
    label: Literal["system_design", "off_topic", "injection"]

class InputGuardrailResult(BaseModel):
    allowed: bool
    sanitized_input: str | None = None
    code: BlockCode | None = None
    reason: str | None = None

def _block(code: BlockCode, reason: str) -> InputGuardrailResult:
    return InputGuardrailResult(allowed=False, code=code, reason=reason)

class InputGaurdrail:
    MAX_INPUT_LENGTH = 2000
    LLM_TIMEOUT_SECONDS = 10

    def __init__(self, llm = None) -> None:
        self._classifier = llm.with_structured_output(ScopeCheck, method="json_schema") if llm else None


    def check_text(self,text:str):
        if len(text) > self.MAX_INPUT_LENGTH:
            return _block(BlockCode.TOO_LONG,f"Input exceeds {self.MAX_INPUT_LENGTH} characters.")
        return InputGuardrailResult(allowed=True,sanitized_input=text)

        ...

    async def validate(self,user_input:str) -> InputGuardrailResult:
        """
        validate user input before passing it to the AI workflow
        """
        result = self.check_text(user_input)
        if not result.allowed or self._classifier is None:
            return result
        try:
            check = await asyncio.wait_for(self._classifier.ainvoke([
                ("system", SCOPE_PROMPT),
                ("human", f"<input>{result.sanitized_input}</input>"),
            ]), timeout= self.LLM_TIMEOUT_SECONDS)

            label = check.label
        except Exception:
            #check failed allowing use input
            return result

        if label == "system_design":
            return result

        code = BlockCode(label)

        return _block(code, MESSAGES[code])
