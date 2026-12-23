from typing import Annotated
from pydantic import BaseModel, StringConstraints

QUERY = Annotated[str,StringConstraints(strip_whitespace=True,min_length=10,max_length=2000)]
ANSWER = Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=1000)]

class StartDesignRequest(BaseModel):
    user_query: QUERY
    thread_id: str | None = None


class ResumeDesignRequest(BaseModel):
    thread_id: str
    answers: dict[str, ANSWER]
