"""
test_computation_chain.py — golden tests for utils/computation_chain.py (Laudon & Laudon 2020,
Fig. 1.4, Processing stage): the visible data -> information chain shown on the result card.

No pytest, no network calls. The chain is a pure read over evaluator.evaluate_submission()'s own
output, so these tests run the real evaluator against test_app.py's real fixtures and assert the
chain never disagrees with, or invents anything beyond, what the engine produced.
Run with: python test_computation_chain.py
"""

import copy

import evaluator
from test_app import CASES
from utils import computation_chain as cc


def _fail(failures: list) -> None:
    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)


def run_chain_matches_engine():
    failures = []
    sub = copy.deepcopy(CASES["strong"])
    sub["disaggregation_status"] = "Partially disaggregated"
    ev = evaluator.evaluate_submission(sub)
    chain = cc.build_computation_chain(sub, ev, scored_on="2026-09-20")

    if len(chain["criteria"]) != len(evaluator.DIMENSION_MAP):
        failures.append(f"expected all {len(evaluator.DIMENSION_MAP)} criteria, got {len(chain['criteria'])}")
    for row in chain["criteria"]:
        comp_key, score_key, max_val = evaluator.DIMENSION_MAP[row["criterion"]]
        engine_val = ev[comp_key][score_key]
        if row["score"] != engine_val or row["max"] != max_val:
            failures.append(f"{row['criterion']}: chain {row['score']}/{row['max']} != engine {engine_val}/{max_val}")

    if chain["axes"]["Confidence"]["final"] != ev["confidence_score"]:
        failures.append("Confidence final total must equal the engine's confidence_score")
    if chain["axes"]["Clarity"]["final"] != ev["clarity_score"]:
        failures.append("Clarity final total must equal the engine's clarity_score")
    if chain["threshold"] != ev["threshold_used"]:
        failures.append("threshold must be the engine's threshold_used, not re-derived")

    st = chain["status"]
    if st is None:
        failures.append("status missing although threshold_used is present")
    else:
        if st["confidence_meets"] != (ev["confidence_score"] >= ev["threshold_used"]):
            failures.append("confidence_meets disagrees with the engine's score/threshold")
        if st["clarity_meets"] != (ev["clarity_score"] >= ev["threshold_used"]):
            failures.append("clarity_meets disagrees with the engine's score/threshold")
        if st["verdict"] != ev["verdict"]:
            failures.append("verdict must pass through unchanged")

    disagg_adj = [a for a in chain["adjustments"] if a["label"] == "Disaggregation bonus"]
    if not disagg_adj or disagg_adj[0]["value"] != 0.08:
        failures.append(f"'Partially disaggregated' should surface the engine's 0.08 bonus, got {disagg_adj}")

    # Determinism: same inputs, same chain.
    if chain != cc.build_computation_chain(sub, ev, scored_on="2026-09-20"):
        failures.append("build_computation_chain is not deterministic")

    # Must not mutate the evaluation it reads.
    ev_before = copy.deepcopy(ev)
    cc.build_computation_chain(sub, ev)
    if ev != ev_before:
        failures.append("build_computation_chain mutated the evaluation dict")

    _fail(failures)
    print("PASS: computation chain — every criterion/axis/threshold/status value equals the engine's own, deterministic, read-only.")


def run_no_fabrication_on_sparse_submission():
    failures = []
    sub = {"result_statement": "Trained farmers.", "evidence": []}
    ev = evaluator.evaluate_submission(sub)
    chain = cc.build_computation_chain(sub, ev)
    declared = dict(chain["declared"])

    if declared["Evidence type"] != "not stated":
        failures.append(f"missing evidence type must read 'not stated', got {declared['Evidence type']!r}")
    if declared["Evidence date"] != "not stated":
        failures.append(f"missing evidence date must read 'not stated', got {declared['Evidence date']!r}")
    if declared["Verifier named"] != "no" or declared["Logframe indicator linked"] != "no":
        failures.append("absent verifier/indicator must read 'no'")
    if declared["Provenance checks answered"] != f"0 of {len(cc.PROVENANCE_ANSWER_KEYS)}":
        failures.append(f"empty checklist must count 0 answered, got {declared['Provenance checks answered']!r}")

    line = chain["provenance_line"]
    if "0 evidence items described" not in line:
        failures.append(f"provenance line should say 0 evidence items, got {line!r}")
    if "self-declared" not in line:
        failures.append("provenance line must label itself self-declared")
    for banned in ("enumerator", "site", "record"):
        if banned in line.lower():
            failures.append(f"provenance line claims {banned!r}, which this app cannot know: {line!r}")
    if "scored" in line:
        failures.append("no scored_on given, so no 'scored' date may appear")

    _fail(failures)
    print("PASS: sparse submission — absent inputs read 'not stated'/'no'/0, provenance line claims only what was declared.")


def run_provenance_counting():
    failures = []
    sub = copy.deepcopy(CASES["strong"])
    line = cc.build_provenance_line(sub, scored_on="2026-09-20")
    total = len(cc.PROVENANCE_ANSWER_KEYS)
    if f"{total} of {total} provenance checks answered" not in line:
        failures.append(f"fully-answered checklist should read {total} of {total}, got {line!r}")
    if "scored 2026-09-20" not in line:
        failures.append("scored_on should appear when supplied")

    sub["provenance_checklist"] = {"sampling_documented": "Yes", "recall_period_ok": "Choose an option...",
                                   "collection_tool_named": ""}
    line = cc.build_provenance_line(sub)
    if f"1 of {total} provenance checks answered" not in line:
        failures.append(f"'Choose an option...' and blank must count as unanswered, got {line!r}")

    # Keep this module's literal key list in agreement with the engine's private list.
    engine_keys = set(evaluator._PROVENANCE_ITEMS) | {"auditor_traceable"}
    if set(cc.PROVENANCE_ANSWER_KEYS) != engine_keys:
        failures.append(f"PROVENANCE_ANSWER_KEYS drifted from evaluator: {set(cc.PROVENANCE_ANSWER_KEYS) ^ engine_keys}")

    _fail(failures)
    print("PASS: provenance counting — unanswered/blank excluded, key list in sync with evaluator.")


def run_quality_lines_and_multiplier():
    failures = []
    sub = copy.deepcopy(CASES["strong"])
    sub["logframe_baseline"] = "487"  # identical to achievement -> data-quality flag
    sub["result_statement"] = "Training may have improved farmer practices, arguably."
    ev = evaluator.evaluate_submission(sub)
    chain = cc.build_computation_chain(sub, ev)
    joined = " ".join(chain["quality_lines"])
    if "Baseline and achievement values are identical" not in joined:
        failures.append("data_quality_flags issue text missing from quality_lines")
    if "Hedge phrasing found" not in joined:
        failures.append("hedge-language finding missing from quality_lines")
    if "advisory only" not in joined:
        failures.append("hedge finding must be labelled advisory (no score impact)")

    clean = evaluator.evaluate_submission(copy.deepcopy(CASES["strong"]))
    clean_chain = cc.build_computation_chain(CASES["strong"], clean)
    if clean_chain["quality_multiplier"] != clean["content_quality_multiplier"]:
        failures.append("quality_multiplier must pass through the engine's value")

    _fail(failures)
    print("PASS: quality lines — data-quality flags and hedge language surfaced, multiplier passed through.")


def run_degrades_on_partial_evaluation():
    failures = []
    # An older saved evaluation (e.g. re-downloaded from My Audits) may lack newer keys.
    chain = cc.build_computation_chain({"evidence": []}, {"confidence_score": 3.0, "clarity_score": 2.0})
    if chain["threshold"] is not None or chain["status"] is not None:
        failures.append("no threshold_used in ev -> threshold/status must be None, not guessed")
    if chain["criteria"] != []:
        failures.append("no components in ev -> no criteria rows")
    if chain["axes"]["Confidence"]["final"] != 3.0:
        failures.append("axis final should still reflect the supplied score")
    _fail(failures)
    print("PASS: partial evaluation — missing threshold/components degrade to None/empty, never invented.")


if __name__ == "__main__":
    run_chain_matches_engine()
    run_no_fabrication_on_sparse_submission()
    run_provenance_counting()
    run_quality_lines_and_multiplier()
    run_degrades_on_partial_evaluation()
