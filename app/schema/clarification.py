from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

def _clean_questions(value):
    """Small models sometimes emit "\\n" or duplicates as list items; drop them."""
    if not isinstance(value, list):
        return value
    cleaned = []
    for item in value:
        if not isinstance(item, str):
            return value  
        text = " ".join(item.split())
        if any(ch.isalnum() for ch in text) and text not in cleaned:
            cleaned.append(text)
    return cleaned

QuestionList = Annotated[list[str],BeforeValidator(_clean_questions)]

class ClarifyingQuestions(BaseModel):
    reasoning: str = Field(min_length=1, max_length=200)
    questions: QuestionList = Field(min_length=2, max_length=4)


class ClarificationAssessment(BaseModel):
    # Field order matters: the model generates fields in this order, so it reasons
    # and writes the questions before committing to needs_followup.
    # followup_questions has no default on purpose: a default makes it optional in
    # the JSON schema, and small models then leave it out.
    reasoning: str = Field(min_length=1, max_length=200)
    followup_questions: QuestionList = Field(max_length=2)
    needs_followup: bool
