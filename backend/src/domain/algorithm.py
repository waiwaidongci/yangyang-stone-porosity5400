"""Stack a linear physical baseline with a nonlinear saturation estimator."""
import numpy as np
from sklearn.ensemble import StackingRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import KFold, train_test_split
from sklearn.neighbors import KNeighborsRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.domain.numeric import matrix, number


FIELDS = ("dry_density", "echo_speed", "capillary_rate", "fissure_mm")
REPEAT_DISAGREEMENT = 2.7
PRIORITY_POROSITY = 28.0


def evaluate(rows, params):
    readings = matrix(rows, FIELDS)
    pore_space = matrix(rows, ["porosity_pct"]).ravel()
    if np.ptp(pore_space) < 1:
        raise ValueError("Reference porosity must span at least one percentage point.")
    train, test = train_test_split(np.arange(len(rows)), test_size=0.25, random_state=51)
    linear = make_pipeline(StandardScaler(), Ridge(alpha=1.4))
    local = make_pipeline(StandardScaler(), KNeighborsRegressor(n_neighbors=5, weights="distance"))
    model = StackingRegressor(
        estimators=[("linear", linear), ("local", local)],
        final_estimator=Ridge(alpha=params.meta_alpha),
        cv=KFold(n_splits=5, shuffle=True, random_state=36),
        n_jobs=1,
    )
    model.fit(readings[train], pore_space[train])
    linear_holdout, local_holdout = model.transform(readings[test]).T
    combined = np.clip(model.predict(readings[test]), 0, 100)
    disagreement = np.abs(linear_holdout - local_holdout)
    return {
        "metrics": {
            "holdout_mae": number(mean_absolute_error(pore_space[test], combined)),
            "linear_only_mae": number(mean_absolute_error(pore_space[test], linear_holdout)),
            "neighbors_only_mae": number(mean_absolute_error(pore_space[test], local_holdout)),
            "repeat_measurements": int(np.count_nonzero(disagreement >= REPEAT_DISAGREEMENT)),
        },
        "diagnostics": {
            "base_meta_weights": dict(zip(("linear", "local"), map(number, model.final_estimator_.coef_))),
            "meta_intercept": number(model.final_estimator_.intercept_),
            "out_of_fold_splits": 5,
            "repeat_above_difference_pct": REPEAT_DISAGREEMENT,
            "priority_at_porosity_pct": PRIORITY_POROSITY,
        },
        "records": [
            {
                "id": rows[index]["id"],
                "estimated_porosity_pct": number(estimate),
                "linear_porosity_pct": number(a),
                "local_porosity_pct": number(b),
                "measured_porosity_pct": number(pore_space[index]),
                "base_disagreement_pct": number(diff),
                "bench_lane": "repeat_capillary" if diff >= REPEAT_DISAGREEMENT else (
                    "priority_saturation" if estimate >= PRIORITY_POROSITY else "routine_saturation"
                ),
                "review": bool(diff >= REPEAT_DISAGREEMENT or estimate >= PRIORITY_POROSITY),
            }
            for index, estimate, a, b, diff in zip(test, combined, linear_holdout, local_holdout, disagreement)
        ],
    }
