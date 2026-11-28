"""
utils/intake_check.py — Laudon & Laudon (2020) Fig. 1.4, Input stage: "Processing needs to know
what it is working with." Data quality has to be visible at intake, not only after scoring.

Until now the data-quality flags, hedge-language findings and logframe-linkage problems only
appeared on the result card AFTER the user committed to scoring, and the Review tab's live
preview never showed them. build_intake_check() runs the SAME deterministic checks the scorer
uses over the current, still-being-edited submission so the user can fix things first.

Pure: no Streamlit, no DB, no API call. It reuses evaluator.py's own functions rather than
re-deriving any rule, so it cannot drift from what scoring will report. It never scores, never
alters the submission, and nothing here is estimated or guessed -- an empty field is simply
reported as empty.

What each item does to the score (stated precisely, from the engine's own contracts, because an
intake panel that overstates its stakes trains users to ignore it):
  * data-quality flags   -- informational, "never applied to the submission or to any score"
  * hedge language       -- advisory, "no score impact"
  * logframe linkage     -- the engine's own issue text; a missing indicator is reported, not scored here
  * unanswered provenance -- scored exactly like "No" (never assumed sound), per
                            evaluator.get_provenance_adjustment()
"""
from __future__ import annotations

from utils.computation_chain import PROVENANCE_ANSWER_KEYS

_UNANSWERED = ("", "Choose an option...")


def build_intake_check(submission: dict, relevant_provenance_keys: list | None = None) -> dict:
    """Run the intake checks over one in-progress submission.

    `relevant_provenance_keys`: the provenance questions this user is actually ASKED for their
    evidence type (the app auto-sets the rest to "Not applicable"). Omit it to count all six.

    Returns {
      "linkage_state": str, "linkage_issues": [str],
      "data_quality_flags": [str],
      "hedge_phrases": [str], "hedge_risk": str,
      "provenance": {"asked": int, "answered": int, "unanswered": [key]},
      "n_concerns": int, "all_clear": bool,
    }"""
    from evaluator import check_data_quality_flags, detect_hedge_language, evaluate_logframe_linkage

    # Shallow copy with non-dict evidence entries dropped: the evaluator's checks assume dicts, and
    # an in-progress draft can hold anything. The caller's dict is never modified.
    submission = dict(submission or {})
    submission["evidence"] = [e for e in (submission.get("evidence") or []) if isinstance(e, dict)]
    evidence = (submission["evidence"] or [{}])[0]
    result_stmt = submission.get("result_statement", "") or ""
    ev_desc = evidence.get("description", "") or ""

    linkage = evaluate_logframe_linkage(
        submission.get("logframe_indicator", "") or "",
        submission.get("logframe_target", "") or "",
        submission.get("logframe_achievement", "") or "",
        result_stmt,
        baseline=submission.get("logframe_baseline", "") or "",
        data_forthcoming=bool(submission.get("logframe_data_forthcoming", False)),
    )
    linkage_issues = [str(i) for i in (linkage.get("issues") or []) if i]

    flags = [f["issue"] for f in (check_data_quality_flags(submission) or []) if f.get("issue")]
    hedge = detect_hedge_language(result_stmt, ev_desc)

    keys = [k for k in (relevant_provenance_keys or PROVENANCE_ANSWER_KEYS) if k in PROVENANCE_ANSWER_KEYS]
    checklist = submission.get("provenance_checklist") or {}
    unanswered = [k for k in keys if str(checklist.get(k, "") or "").strip() in _UNANSWERED]

    hedge_phrases = list(hedge.get("hedge_phrases_found") or [])
    n_concerns = len(linkage_issues) + len(flags) + (1 if hedge_phrases else 0) + len(unanswered)
    return {
        "linkage_state": linkage.get("state", ""),
        "linkage_issues": linkage_issues,
        "data_quality_flags": flags,
        "hedge_phrases": hedge_phrases,
        "hedge_risk": hedge.get("risk_level", "none"),
        "provenance": {"asked": len(keys), "answered": len(keys) - len(unanswered), "unanswered": unanswered},
        "n_concerns": n_concerns,
        "all_clear": n_concerns == 0,
    }
