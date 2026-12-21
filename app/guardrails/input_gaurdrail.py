from pydantic import BaseModel

class InputGaurdrailResult(BaseModel):
    allowed: bool
    sanitized_input: str | None = None
    reason: str | None = None

class InputGaurdrail:
    MAX_INPUT_LENGTH = 2000

    def validate(self,user_input:str) -> InputGaurdrailResult:
        """
        validate user input before passing it to the AI workflow
        """

        if not isinstance(user_input,str):
            return InputGaurdrailResult(
                allowed=False,
                reason="Input must be a string."
            )

        sanitize_input = user_input.strip()

        if not sanitize_input:
            return InputGaurdrailResult(
                allowed=False,
                reason="Input cannot be empty."
            )
        if len(sanitize_input) > self.MAX_INPUT_LENGTH:
            return InputGaurdrailResult(
                allowed=False,
                reason=(
                    f"Input exceeds maximum allowed length "
                    f"of {self.MAX_INPUT_LENGTH} characters."
                )
            )

        return InputGaurdrailResult(
            allowed=True,
            sanitized_input=sanitize_input
        )

