"""Return bounded, ordered review candidates from a completed computation."""
from src.enums import RunState
from src.errors import Problem
from src.services.runs import detail


def candidates(run_id, limit, offset):
    run = detail(run_id)
    if run["state"] != RunState.SUCCEEDED:
        raise Problem(409, "triage_not_ready", "Triage requires a successful run.")
    result = run["report"]
    flagged = [record for record in result["artifact"]["records"] if record["review"]]
    return {
        "run_id": run["id"],
        "next_action": result["handoff"]["action"],
        "total": len(flagged),
        "offset": offset,
        "items": flagged[offset:offset + limit],
    }
