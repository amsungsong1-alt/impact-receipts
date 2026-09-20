"""
utils/computation_chain.py — Laudon & Laudon (2020) Fig. 1.4, Processing stage.

Laudon's distinction is data (raw) vs. information (meaningful): the Processing stage is only
trustworthy if the transformation between the two is visible. Screen 2 already shows the end
result (scores, badge, verdict); this module makes the chain in between explicit --
declared inputs -> quality checks -> per-criterion scores -> axis totals -> threshold -> status.

Pure: no Streamlit, no DB, no API call. It only READS an already-computed
evaluator.evaluate_submission() result and the submission dict it was computed from. It never
recomputes a score (so it cannot drift from evaluator.py -- every number here is one the engine
already produced) and never touches confidence_score/clarity_score. Nothing is estimated or
imputed: anything the user didn't supply renders as "not stated", never a guess -- the
provenance line in particular reports only what was self-declared.
"""
from __future__ import annotations

# The 5 checklist items evaluator._PROVENANCE_ITEMS scores plus the separate
# auditor_traceable answer -- kept as a literal here (not imported) since evaluator's own
# list is private; test_computation_chain.py asserts the two stay in agreement.
PROVENANCE_ANSWER_KEYS = (
    "sampling_documented", "double_counting_checked", "collection_tool_named",
    "collector_independent", "recall_period_ok", "auditor_traceable",
)

_UNANSWERED = ("", "Choose an option...")


def _answered_provenance_count(checklist: dict) -> int:
    checklist = checklist or {}
    return sum(
        1 for k in PROVENANCE_ANSWER_KEYS
        if str(checklist.get(k, "") or "").strip() not in _UNANSWERED
    )


def _first_evidence(submission: dict) -> dict:
    ev_list = submission.get("evidence") or []
    return ev_list[0] if ev_list else {}


def build_provenance_line(submission: dict, scored_on: str = "") -> str:
    """One-line, honest provenance for a result: only what the user declared.
    This app doesn't hold field records, so it can't count enumerators or sites --
    it says how many evidence items were described and how many provenance checks
    were answered, and labels all of it self-declared."""
    evidence_list = submission.get("evidence") or []
    first = _first_evidence(submission)
    ev_type = (first.get("type") or "").strip()
    answered = _answered_provenance_count(submission.get("provenance_checklist"))
    total = len(PROVENANCE_ANSWER_KEYS)

    n = len(evidence_list)
    parts = [f"{n} evidence item{'s' if n != 1 else ''} described"]
    if ev_type:
        parts.append(f"type: {ev_type}")
    parts.append(f"{answered} of {total} provenance checks answered")
    parts.append("all self-declared")
    if scored_on:
        parts.append(f"scored {scored_on}")
    return " · ".join(parts)


def build_computation_chain(submission: dict, ev: dict, scored_on: str = "") -> dict:
    """Assemble the visible Input -> Processing chain for one scored result.
    See module docstring; `ev` is evaluate_submission()'s return dict."""
    from evaluator import DIMENSION_MAP

    first = _first_evidence(submission)
    conf_comp = ev.get("confidence_components", {}) or {}
    clar_comp = ev.get("clarity_components", {}) or {}

    # 1. Declared inputs (Input stage, as the scorer received it)
    disagg = submission.get("disaggregation_status") or "Not specified"
    declared = [
        ("Logframe indicator linked", "yes" if (submission.get("logframe_indicator") or "").strip() else "no"),
        ("Evidence type", (first.get("type") or "").strip() or "not stated"),
        ("Verifier named", "yes" if (first.get("verified_by") or "").strip() else "no"),
        ("Evidence date", (first.get("recency") or "").strip() or "not stated"),
        ("Provenance checks answered",
         f"{_answered_provenance_count(submission.get('provenance_checklist'))} of {len(PROVENANCE_ANSWER_KEYS)}"),
        ("Disaggregation", disagg),
    ]

    # 2. Quality checks (flag-never-correct: none of these alter a score by themselves,
    #    except the content-quality multiplier which the engine applies and reports)
    quality_lines = [f["issue"] for f in (ev.get("data_quality_flags") or []) if f.get("issue")]
    quality_lines += list(ev.get("content_issues") or [])
    hedge = ev.get("hedge_language") or {}
    if hedge.get("hedge_phrase_count"):
        quality_lines.append(
            "Hedge phrasing found (" + ", ".join(hedge.get("hedge_phrases_found", []))
            + f") — {hedge.get('risk_level', 'unknown')} risk; advisory only, no score impact."
        )
    multiplier = ev.get("content_quality_multiplier", 1.0)

    # 3. Per-criterion scores, exactly as the engine produced them
    criteria = []
    for criterion, (comp_key, score_key, max_val) in DIMENSION_MAP.items():
        comps = conf_comp if comp_key == "confidence_components" else clar_comp
        if score_key not in comps:
            continue
        criteria.append({
            "criterion": criterion,
            "axis": "Confidence" if comp_key == "confidence_components" else "Clarity",
            "score": comps[score_key],
            "max": max_val,
        })

    # 4. Adjustments already folded into the numbers above (value None = applied, size not
    #    restated here so this module never carries a copy of an evaluator constant).
    adjustments = []
    bv = ev.get("beneficiary_voice_bonus") or 0
    if bv:
        adjustments.append({"axis": "Confidence", "label": "Beneficiary-voice bonus", "value": bv})
    prov = conf_comp.get("provenance_adjustment") or 0
    if prov:
        adjustments.append({"axis": "Confidence", "label": "Provenance checklist (inside Verification)", "value": prov})
    disagg_bonus = clar_comp.get("disaggregation_bonus") or 0
    if disagg_bonus:
        adjustments.append({"axis": "Clarity", "label": "Disaggregation bonus", "value": disagg_bonus})
    maturity = (ev.get("indicator_maturity") or {}).get("adjustment") or 0
    if maturity:
        adjustments.append({"axis": "Clarity", "label": "Indicator-maturity adjustment", "value": maturity})
    if (ev.get("logframe_linkage") or {}).get("direction_mismatch"):
        adjustments.append({"axis": "Clarity", "label": "Direction-mismatch penalty (indicator vs. reported movement)", "value": None})

    # 5. Axis totals: raw (before the content-quality multiplier) -> final
    axes = {
        "Confidence": {"raw": ev.get("raw_confidence_score"), "final": ev.get("confidence_score")},
        "Clarity":    {"raw": ev.get("raw_clarity_score"),    "final": ev.get("clarity_score")},
    }

    # 6. Threshold (org-type-aware) and resulting status
    threshold = ev.get("threshold_used")
    status = None
    if threshold is not None:
        status = {
            "confidence_meets": (ev.get("confidence_score") or 0) >= threshold,
            "clarity_meets": (ev.get("clarity_score") or 0) >= threshold,
            "verdict": ev.get("verdict", ""),
        }

    return {
        "provenance_line": build_provenance_line(submission, scored_on),
        "declared": declared,
        "quality_lines": quality_lines,
        "quality_multiplier": multiplier,
        "criteria": criteria,
        "adjustments": adjustments,
        "axes": axes,
        "threshold": threshold,
        "track_label": ev.get("track_label", ""),
        "status": status,
    }
