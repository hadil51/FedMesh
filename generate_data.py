"""Generate 3 fake student datasets (one per domain) with the SAME schema.
Each domain has a slightly different profile, so the data is not identical
(this is realistic for Federated Learning).
"""
import numpy as np
import pandas as pd

rng = np.random.default_rng(42)

# domain name -> (number of students, avg grade mean, attendance mean)
DOMAINS = {
    "informatique": (600, 12.5, 0.82),
    "gestion":      (450, 11.5, 0.78),
    "genie":        (300, 12.0, 0.85),
}


def make_domain(name, n, grade_mean, att_mean):
    attendance_rate = np.clip(rng.normal(att_mean, 0.12, n), 0.2, 1.0)
    avg_grade = np.clip(rng.normal(grade_mean, 3.0, n), 0, 20)
    study_hours_week = np.clip(rng.normal(10, 4, n), 0, 40)
    assignments_pct = np.clip(rng.normal(0.75, 0.18, n), 0, 1)
    previous_failures = rng.poisson(0.6, n)
    works_part_time = rng.integers(0, 2, n)

    # hidden rule that creates the label "failed" (1 = student fails)
    score = (
        -0.45 * (avg_grade - 12)
        - 3.0 * (attendance_rate - 0.8)
        - 0.08 * (study_hours_week - 10)
        - 2.0 * (assignments_pct - 0.75)
        + 0.6 * previous_failures
        + 0.4 * works_part_time
    )
    prob = 1 / (1 + np.exp(-score))
    failed = (rng.random(n) < prob).astype(int)

    return pd.DataFrame({
        "id_etudiant": [f"{name[:3].upper()}{i:04d}" for i in range(n)],
        "taux_presence": attendance_rate.round(3),
        "moyenne": avg_grade.round(2),
        "heures_etude_semaine": study_hours_week.round(1),
        "taux_devoirs_rendus": assignments_pct.round(3),
        "echecs_precedents": previous_failures,
        "travaille_temps_partiel": works_part_time,
        "echec": failed,
    })


if __name__ == "__main__":
    for name, (n, g, a) in DOMAINS.items():
        df = make_domain(name, n, g, a)
        df.to_csv(f"etudiants_{name}.csv", index=False)
        print(name, df.shape, "fail rate:", round(df["echec"].mean(), 2))
