from typing import Any
from pydantic import BaseModel, ValidationError

class OutputGuardrailResult(BaseModel):
    passed: bool
    validated_output: BaseModel | None = None
    errors: list[str] = []

class OutputGaurdrail:
    def validate(
        self,
        output: Any,
        schema: type[BaseModel]
    ):
        try:
            validated_output = schema.model_validate(output)
            return OutputGuardrailResult(
                passed=True,
                validated_output=validated_output
            )

        except ValidationError as exc:
            errors = [
                f"{'.'.join(str(part) for part in error['loc'])}: "
                f"{error['msg']}"
                for error in exc.errors()
            ]
            return OutputGuardrailResult(
                passed=False,
                errors=errors,
            )

