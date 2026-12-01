"""Deterministic simulated observations for the documented workflow."""
import numpy as np


def observation(i, rng):
    density = rng.uniform(1.7, 3.0)
    echo = rng.uniform(1400, 4500)
    capillary = rng.uniform(0.3, 7.8)
    cracks = rng.uniform(0.0, 1.3)
    porosity = 20.5 - 4.2 * (density - 2.3) - (echo - 2200) / 390
    porosity += 0.68 * capillary + 0.4 * cracks * capillary ** 1.55 + rng.normal(0, 0.7)
    return {"dry_density": density, "echo_speed": echo, "capillary_rate": capillary,
            "fissure_mm": cracks, "porosity_pct": porosity}


def sample_rows():
    rng = np.random.default_rng(563)
    rows = []
    for i in range(180):
        observation_data = observation(i, rng)
        values = {key: value.item() if isinstance(value, np.generic) else value
                  for key, value in observation_data.items()}
        rows.append({"id": f"stone-poro-{i + 1:03d}", **values})
    return rows
