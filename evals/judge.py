from dotenv import load_dotenv

load_dotenv()

import json
import os
import sys
from pathlib import Path

from langchain.chat_models import init_chat_model
from pydantic import BaseModel, Field

from evals.cases import CASES

#MODEL = os.environ.get("JUDGE_MODEL", "ollama:deepseek-r1:1.5b")
MODEL = os.environ.get("JUDGE_MODEL", "ollama:qwen2.5:3b")

PROMPT = """You are a strict staff engineer grading a system design.

Product: {query}
What the user told us: {answers}

Checklist:
{checklist}

Design:
{design}

1. checklist: one entry per checklist item, in order. Quote the part of the design
   that proves it in evidence, or write "missing". Then set met. If you are not
   sure, met is false.
2. correctness, 1 to 5: do the technical choices work at this scale?
   1 = would fail in production, 3 = works with clear problems, 5 = no real problems.
3. tradeoffs, 1 to 5: does it explain why, for this product?
   1 = no reasons, 3 = generic reasons, 5 = specific reasons with the downsides.
Do not reward length."""


class ChecklistItem(BaseModel):
    number: int
    evidence: str  # before met, so the model looks for proof first
    met: bool


class Grade(BaseModel):
    checklist: list[ChecklistItem]
    reasoning: str
    correctness: int = Field(ge=1, le=5)
    tradeoffs: int = Field(ge=1, le=5)


def build_judge():
    options = {"temperature": 0}
    if MODEL.startswith("ollama:"):
        options["num_ctx"] = 16384  # Ollama silently cuts longer prompts
        options["num_predict"] = 2048  # stop a model that never finishes
        options["reasoning"] = False  # answer directly, without a thinking phase
    return init_chat_model(MODEL, **options).with_structured_output(Grade)


def score(grade: Grade, total: int) -> int:
    """Checklist is half of the score, the two ratings are a quarter each."""
    met = len({i.number for i in grade.checklist if i.met and 1 <= i.number <= total})
    rating = lambda r: (r - 1) / 4
    return round(100 * (
        0.5 * met / total
        + 0.25 * rating(grade.correctness)
        + 0.25 * rating(grade.tradeoffs)))


def readable(design: dict) -> str:
    """Leave out the bulky API examples and the reviewer's own opinion."""
    design = {k: v for k, v in design.items()
              if k not in ("review_feedback", "review_iterations", "errors")}
    if design.get("api_design"):
        design["api_design"] = design["api_design"] | {"endpoints": [
            {k: e[k] for k in ("method", "path", "description", "requires_auth")}
            for e in design["api_design"]["endpoints"]]}
    return json.dumps(design)


def main():
    judge = build_judge()
    cases = {c["id"]: c for c in CASES}
    for file in sorted((Path("evals/results") / sys.argv[1]).glob("*.json")):
        result = json.loads(file.read_text())
        case = cases[result["case"]]
        items = case["must_have"]
        try:
            grade = judge.invoke(PROMPT.format(
                query=case["query"],
                answers=json.dumps(case["answers"]),
                checklist="\n".join(f"{n}. {t}" for n, t in enumerate(items, 1)),
                design=readable(result["design"])))
            if grade is None:
                raise ValueError("the judge returned no grade")
        except Exception as exc:
            print(f"{case['id']}: judge failed, {exc}")
            continue
        result["judge_model"] = MODEL
        result["judge_score"] = score(grade, len(items))
        result["grade"] = grade.model_dump()
        file.write_text(json.dumps(result, indent=2))
        print(f"{case['id']}: {result['judge_score']}% | {grade.reasoning}")


if __name__ == "__main__":
    main()
