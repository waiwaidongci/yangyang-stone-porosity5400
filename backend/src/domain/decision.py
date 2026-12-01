"""Handoff criterion for 石材切片开放孔隙率外推."""


RULE = {"metric": 'holdout_mae', "operator": '<=', "threshold": 3.5,
        "success_action": 'assign_saturation_bench', "fallback_action": 'repeat_capillary_measurement'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value <= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
