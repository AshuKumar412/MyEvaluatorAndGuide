"""Daily Score (0-100) and Grade (S/A/B/C/F) calculation.

Weights:
- Task Completion: 40% (completed daily tasks / total scheduled daily tasks)
- Quiz / Test Accuracy: 35% (weighted average accuracy of today's quizzes & practice logs)
- Speed Efficiency: 15% (ratio of estimated time to actual time, capped at 100%)
- Consistency Bonus: 10% (active streak contribution, maxes out at 7+ day streak)
"""

from __future__ import annotations

WEIGHT_TASK = 0.40
WEIGHT_ACCURACY = 0.35
WEIGHT_SPEED = 0.15
WEIGHT_CONSISTENCY = 0.10


def compute_grade(score: float) -> str:
    """Map numeric score (0-100) to S/A/B/C/F grade."""
    if score >= 90.0:
        return "S"
    if score >= 75.0:
        return "A"
    if score >= 60.0:
        return "B"
    if score >= 40.0:
        return "C"
    return "F"


def compute_daily_score(
    completion_pct: float,
    accuracy_pct: float,
    speed_efficiency_pct: float,
    streak_days: int,
) -> tuple[float, str]:
    """Compute Daily Score (0-100) and letter grade."""
    comp = max(0.0, min(100.0, float(completion_pct)))
    acc = max(0.0, min(100.0, float(accuracy_pct)))
    spd = max(0.0, min(100.0, float(speed_efficiency_pct)))
    cons = min(100.0, max(0.0, float(streak_days)) * (100.0 / 7.0))

    total = (
        comp * WEIGHT_TASK
        + acc * WEIGHT_ACCURACY
        + spd * WEIGHT_SPEED
        + cons * WEIGHT_CONSISTENCY
    )
    score = round(max(0.0, min(100.0, total)), 1)
    return score, compute_grade(score)
