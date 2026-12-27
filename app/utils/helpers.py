def format_response(thread_id: str, result: dict) -> dict:
    if "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        return {
            "status": "waiting_for_input",
            "thread_id": thread_id,
            "message": payload["message"],
            "questions": payload["questions"],
        }

    return {
        # run_status is None on success, so a .get() default would never be used
        "status": result.get("run_status") or "complete",
        "thread_id": thread_id,
        "state": result,
    }
