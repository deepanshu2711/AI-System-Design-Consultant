import asyncio
import json
import uuid
import time
import argparse
from datetime import datetime
from typing import cast
from pathlib import Path
from langchain_core.runnables import RunnableConfig
from fastapi.encoders import jsonable_encoder


from app.grpahs.supervisor_graph import supervisor_graph
from app.state.desgin_state import DesignState
from evals.cases import CASES
from evals.checks import run_checks

async def run_case(case:dict):
    config: RunnableConfig = {"configurable": {"thread_id": str(uuid.uuid4())}}
    initial_state = cast(DesignState, {
        **dict.fromkeys(DesignState.__annotations__),  # every field starts as None
        "user_query": case["query"],
        "user_clarifications": case["answers"],  # skips the question step
        "messages": [],
        "errors": [],
    })
    start = time.perf_counter()
    crash = None
    try:
        await supervisor_graph.ainvoke(initial_state,config)
    except Exception as exc: 
        crash = f"{type(exc).__name__}: {exc}"
    state = (await supervisor_graph.aget_state(config)).values
    checks = {"did not crash": crash is None, **run_checks(case, state)}
    return {
        "case": case["id"],
        "seconds": round(time.perf_counter() - start),
        "crash": crash,
        "checks": checks,
        "check_score": round(100 * sum(checks.values()) / len(checks)),
        "design": jsonable_encoder({k: v for k, v in state.items() if k != "messages"}),
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    parser.add_argument("--case", choices=[c['id'] for c in CASES])
    args = parser.parse_args()

    folder = Path("evals/results") / args.name
    folder.mkdir(parents=True,exist_ok=True)

    for case in CASES:
        if args.case and case['id'] != args.case:
            continue
        #NOTE: if case matches then run case here
        result = await run_case(case)
        (folder / f"{case['id']}.json").write_text(json.dumps(result, indent=2))
        print(f"\n{case['id']}: {result['check_score']}% in {result['seconds']}s")
        for name, passed in result["checks"].items():
            if not passed:
                print(f"  FAILED: {name}")
    print(f"\nSaved in {folder}")

    return

if __name__ == "__main__":
    asyncio.run(main())

