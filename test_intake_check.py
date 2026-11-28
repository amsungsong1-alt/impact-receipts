"""
test_intake_check.py — golden tests for utils/intake_check.py (Laudon & Laudon 2020, Fig. 1.4, Input
stage): data quality made visible at intake, before scoring.

No pytest, no network calls. The intake check reuses evaluator.py's own checks, so the central
assertion is that it can never disagree with what scoring will later report for the same
submission -- plus it must not alter its input, must report empty fields as empty (never guess),
and must count only the provenance questions the user is actually asked.
Run with: python test_intake_check.py
"""

import copy

import evaluator
from test_app import CASES
from utils import intake_check as ic
from utils.computation_chain import PROVENANCE_ANSWER_KEYS


def _fail(failures: list) -> None:
    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)


def run_matches_scorer():
    """For every real fixture, the intake check equals what evaluate_submission() reports."""
    failures = []
    for name, sub in CASES.items():
        sub = copy.deepcopy(sub)
        ev = evaluator.evaluate_submission(sub)
        chk = ic.build_intake_check(sub)
        if chk["linkage_issues"] != [str(i) for i in ev["logframe_linkage"].get("issues", []) if i]:
            failures.append(f"{name}: linkage issues differ from the scorer's")
        if chk["linkage_state"] != ev["logframe_linkage"].get("state"):
            failures.append(f"{name}: linkage state differs from the scorer's")
        if chk["data_quality_flags"] != [f["issue"] for f in ev["data_quality_flags"]]:
            failures.append(f"{name}: data-quality flags differ from the scorer's")
        if chk["hedge_phrases"] != ev["hedge_language"]["hedge_phrases_found"] or chk["hedge_risk"] != ev["hedge_language"]["risk_level"]:
            failures.append(f"{name}: hedge findings differ from the scorer's")
        if chk["all_clear"] != (chk["n_concerns"] == 0):
            failures.append(f"{name}: all_clear must mean exactly zero concerns")
    _fail(failures)
    print(f"PASS: intake check equals the scorer's own linkage/flag/hedge output on all {len(CASES)} fixtures.")


def run_concerns_and_clear():
    failures = []
    strong = ic.build_intake_check(copy.deepcopy(CASES["strong"]))
    if not strong["all_clear"] or strong["n_concerns"] != 0 or strong["provenance"]["unanswered"]:
        failures.append(f"the strong fixture should be all clear, got {strong}")

    weak = ic.build_intake_check(copy.deepcopy(CASES["weak"]))
    if weak["all_clear"] or weak["linkage_state"] != "MISSING" or not weak["linkage_issues"]:
        failures.append("a submission with no indicator must report a MISSING linkage concern")
    if weak["provenance"]["answered"] != 0 or weak["provenance"]["asked"] != len(PROVENANCE_ANSWER_KEYS):
        failures.append(f"an empty checklist should show 0 answered of all {len(PROVENANCE_ANSWER_KEYS)}: {weak['provenance']}")
    expected = len(weak["linkage_issues"]) + len(weak["data_quality_flags"]) + (1 if weak["hedge_phrases"] else 0) + len(weak["provenance"]["unanswered"])
    if weak["n_concerns"] != expected:
        failures.append(f"n_concerns should sum the parts ({expected}), got {weak['n_concerns']}")

    # A duplicated baseline/achievement is surfaced BEFORE scoring, and hedged wording is found.
    sub = copy.deepcopy(CASES["strong"])
    sub["logframe_baseline"] = sub["logframe_achievement"]
    sub["result_statement"] += " This may have contributed, arguably, to change."
    chk = ic.build_intake_check(sub)
    if not any("identical" in f for f in chk["data_quality_flags"]):
        failures.append("a baseline identical to the achievement must be flagged at intake")
    if not chk["hedge_phrases"] or chk["hedge_risk"] == "none":
        failures.append("hedged wording must be found at intake")
    if chk["all_clear"]:
        failures.append("flags/hedging must clear the all_clear state")
    _fail(failures)
    print("PASS: intake check — clear when clean, concerns summed, duplicate baseline and hedged wording caught pre-scoring.")


def run_provenance_relevance():
    failures = []
    sub = copy.deepcopy(CASES["strong"])
    sub["provenance_checklist"] = {"double_counting_checked": "Yes"}

    # Only the questions the user is asked count; the rest are not held against them.
    asked = ["double_counting_checked", "collector_independent", "auditor_traceable"]
    chk = ic.build_intake_check(sub, asked)
    prov = chk["provenance"]
    if prov["asked"] != 3 or prov["answered"] != 1 or sorted(prov["unanswered"]) != ["auditor_traceable", "collector_independent"]:
        failures.append(f"relevant-keys counting wrong: {prov}")

    # 'Not applicable' is an answer; 'Choose an option...' and blank are not.
    sub["provenance_checklist"] = {"double_counting_checked": "Not applicable", "collector_independent": "Choose an option...",
                                   "auditor_traceable": ""}
    prov = ic.build_intake_check(sub, asked)["provenance"]
    if prov["answered"] != 1 or "double_counting_checked" in prov["unanswered"]:
        failures.append(f"'Not applicable' must count as answered; placeholders/blank must not: {prov}")

    # Unknown keys are ignored (never invented as questions); omitting the list means all six.
    if ic.build_intake_check(sub, ["not_a_key"])["provenance"]["asked"] != 0:
        failures.append("unknown provenance keys must be ignored")
    if ic.build_intake_check(sub)["provenance"]["asked"] != len(PROVENANCE_ANSWER_KEYS):
        failures.append("omitting relevant keys should count all six")
    _fail(failures)
    print("PASS: provenance relevance — counts only the questions asked, 'Not applicable' is an answer, unknown keys ignored.")


def run_purity_and_degradation():
    failures = []
    sub = copy.deepcopy(CASES["weak"])
    before = copy.deepcopy(sub)
    a = ic.build_intake_check(sub, ["sampling_documented"])
    if sub != before:
        failures.append("build_intake_check mutated its input")
    if a != ic.build_intake_check(sub, ["sampling_documented"]):
        failures.append("build_intake_check is not deterministic")

    # Empty / partial input never raises and never invents content.
    for label, bad in (("empty dict", {}), ("None", None), ("no evidence", {"result_statement": "x", "evidence": []}),
                       ("None evidence entry", {"evidence": [None]})):
        try:
            r = ic.build_intake_check(bad)
        except Exception as exc:
            failures.append(f"raised on {label}: {exc!r}")
            continue
        if r["data_quality_flags"] or r["hedge_phrases"]:
            failures.append(f"{label}: invented a flag/hedge finding from nothing")
        if r["linkage_state"] != "MISSING":
            failures.append(f"{label}: an absent indicator must read MISSING, got {r['linkage_state']!r}")
    _fail(failures)
    print("PASS: purity — input untouched, deterministic, empty/partial input degrades without inventing anything.")


if __name__ == "__main__":
    run_matches_scorer()
    run_concerns_and_clear()
    run_provenance_relevance()
    run_purity_and_degradation()
