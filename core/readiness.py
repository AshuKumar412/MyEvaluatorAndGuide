"""Placement Readiness Score, linear-slope ETA prediction, and Company Readiness gauges."""

from __future__ import annotations

import json
from typing import Any

import numpy as np

from core.auth import DEFAULT_COMPANY_WEIGHTS
from core.storage import Storage


def compute_readiness_and_companies(
    storage: Storage, user_id: int
) -> dict[str, Any]:
    """Compute overall Placement Readiness (0-100%), ETA day prediction, and company gauges."""
    evals = storage.query_all(
        "SELECT eval_date, daily_score, completion_pct FROM daily_evaluations WHERE user_id = ? ORDER BY eval_date ASC",
        (user_id,),
    )
    attempts = storage.query_all(
        "SELECT accuracy, result_json FROM attempts WHERE user_id = ? AND status = 'submitted'",
        (user_id,),
    )
    settings = storage.query_one("SELECT company_weights_json FROM user_settings WHERE user_id = ?", (user_id,))
    try:
        weights = json.loads(settings["company_weights_json"]) if settings else DEFAULT_COMPANY_WEIGHTS
    except Exception:
        weights = DEFAULT_COMPANY_WEIGHTS

    # Subject accuracy map
    subj_totals: dict[str, list[float]] = {}
    for att in attempts:
        try:
            res = json.loads(att.get("result_json") or "{}")
            for item in res.get("items", []):
                s = item.get("subject", "General")
                subj_totals.setdefault(s, [0.0, 0.0])
                subj_totals[s][0] += 1.0
                if item.get("is_correct"):
                    subj_totals[s][1] += 1.0
        except Exception:
            pass

    subj_acc = {
        s: round((v[1] / v[0]) * 100.0, 1) if v[0] > 0 else 0.0
        for s, v in subj_totals.items()
    }

    # Overall readiness: 50% avg test accuracy + 50% avg daily score (or syllabus completion)
    avg_test_acc = (
        sum(float(a["accuracy"]) for a in attempts) / len(attempts) if attempts else 0.0
    )
    avg_daily = (
        sum(float(e["daily_score"]) for e in evals) / len(evals) if evals else 0.0
    )
    readiness = round(min(100.0, 0.55 * avg_test_acc + 0.45 * avg_daily), 1)

    # Prediction: simple linear regression on daily_score/readiness progression (requires >= 5 days)
    prediction_msg = "Insufficient data (need at least 5 evaluated days for pace prediction)."
    if len(evals) >= 5:
        y = np.array([float(e["daily_score"]) for e in evals], dtype=float)
        x = np.arange(1, len(y) + 1, dtype=float)
        slope, intercept = np.polyfit(x, y, 1)
        target = 80.0
        if readiness >= target:
            prediction_msg = "You have already reached the 80%+ placement-ready benchmark!"
        elif slope > 0.05:
            est_day = int(round((target - intercept) / slope))
            est_day = max(len(y) + 1, min(365, est_day))
            prediction_msg = f"At your current pace (+{slope:.2f} pts/day), you'll reach 80% readiness by Day {est_day}."
        else:
            prediction_msg = "Current pace is flat; increase daily accuracy and task completion to hit 80% by Day 90."

    # Company-type readiness gauges
    company_scores: dict[str, float] = {}
    for comp_type, w_map in weights.items():
        total_w = sum(w_map.values()) or 1.0
        weighted_sum = 0.0
        for subj, w in w_map.items():
            # Match exact or substring
            matched_acc = subj_acc.get(subj, 0.0)
            if matched_acc == 0.0:
                for k, v in subj_acc.items():
                    if subj.lower() in k.lower():
                        matched_acc = v
                        break
            weighted_sum += matched_acc * w
        company_scores[comp_type] = round(weighted_sum / total_w, 1)

    return {
        "readiness_score": readiness,
        "prediction_msg": prediction_msg,
        "subject_accuracy": subj_acc,
        "company_scores": company_scores,
        "evaluated_days": len(evals),
    }
