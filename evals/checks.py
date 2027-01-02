from app.agents.architecture_reviewer import check_facts

SECTIONS = [
    "clarified_requirements", "traffic_estimates", "capacity_plan",
    "database_design", "cache_design", "queue_expert", "api_design",
    "microservice_design", "review_feedback",
]
MEDIA_SECTIONS = ["cdn_design", "storage_design"]

def run_checks(case: dict, state: dict) -> dict[str, bool]:
    needed = SECTIONS + (MEDIA_SECTIONS if case["media"] else [])
    checks = {f"has {name}": bool(state.get(name)) for name in needed}

    checks["no agent errors"] = not state.get("errors")

    # A missing section fails its checks instead of crashing the eval.
    requirements = state.get("clarified_requirements")
    checks["media detected correctly"] = bool(
        requirements and requirements.involves_media_content == case["media"])

    traffic = state.get("traffic_estimates")
    low, high = case["avg_rps"]
    checks["DAU matches the answer"] = bool(
        traffic and abs(traffic.dau - case["dau"]) <= case["dau"] * 0.05)
    checks["average RPS is realistic"] = bool(
        traffic and low <= traffic.avg_rps <= high)

    database, services = state.get("database_design"), state.get("microservice_design")
    owned = {t for s in services.services for t in s.owns_data} if services else set()
    checks["every table has an owner"] = bool(
        database and services and {t.name for t in database.tables} <= owned)

    checks["sections agree with each other"] = bool(
        database and state.get("cache_design") and not check_facts(state))

    review = state.get("review_feedback")
    checks["reviewer approved"] = bool(review and review.approved)

    cache = state.get("cache_design")
    checks["cache memory is realistic"] = bool(
        cache and cache.estimated_memory_gb <= 50_000)

    return checks
