"""
test_briefs.py — golden tests for utils/briefs.py (Laudon & Laudon 2020, Fig. 1.4, Output stage):
the programme-staff brief and the internal-learning brief built from an already-scored result.

No pytest, no network calls. The briefs are pure string assembly over evaluate_submission()'s own
output, so these tests run the real evaluator on test_app.py's real fixtures and assert the briefs
(a) show only what the engine/user produced, (b) escape user-authored text, and (c) degrade
cleanly when inputs are missing. Run with: python test_briefs.py
"""

import copy
import re

import evaluator
from test_app import CASES
from utils import briefs


def _fail(failures: list) -> None:
    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)


def _scored(name: str, **overrides):
    sub = copy.deepcopy(CASES[name])
    sub.update(overrides)
    return sub, evaluator.evaluate_submission(sub)


def run_programme_brief():
    failures = []
    sub, ev = _scored("weak")
    html = briefs.build_programme_brief_html([sub], [ev], generated_on="2026-09-20", max_fixes=5)

    if "Programme staff brief" not in html or "Generated 2026-09-20" not in html:
        failures.append("title/generated date missing")
    if ev["verdict"] not in html:
        failures.append("the engine's own verdict must appear verbatim")
    if f"{ev['confidence_score']} / 5.0" not in html or f"{ev['clarity_score']} / 5.0" not in html:
        failures.append("both axis scores must appear")
    if f"{ev['threshold_used']}" not in html or "below your threshold" not in html:
        failures.append("threshold and a below-threshold status must appear for the weak fixture")

    # Fixes: ranked by score impact, capped, and each is the engine's own message (escaped).
    ranked = briefs.ranked_fixes(ev)
    impacts = [f.get("score_impact_value") or 0 for f in ranked]
    if impacts != sorted(impacts, reverse=True):
        failures.append(f"ranked_fixes not in descending impact order: {impacts}")
    if len(ev["fixes"]) < 6:
        failures.append("fixture assumption broke: 'weak' should have more than 5 fixes")
    shown = ranked[:5]
    positions = [html.find(briefs._e(f["message"])) for f in shown]
    if any(p < 0 for p in positions):
        failures.append("a top-5 fix message is missing from the brief")
    elif positions != sorted(positions):
        failures.append("fixes must appear in ranked order")
    for hidden in ranked[5:]:
        if briefs._e(hidden["message"]) in html and hidden["message"] not in [f["message"] for f in shown]:
            failures.append("a fix beyond max_fixes leaked into the brief")
    if f"Showing the 5 highest-impact of {len(ev['fixes'])} fixes" not in html:
        failures.append("the cap note must say how many fixes were left out")
    if html.count("Owner: ______________") != 5:
        failures.append("each listed fix should carry a blank owner/done line")

    if ev["weakest_link"].get("weakest_dimension") and ev["weakest_link"]["weakest_dimension"] not in html:
        failures.append("weakest link dimension missing")

    # A clean result has no double-check box; a no-fix result says so honestly.
    clean_sub, clean_ev = _scored("strong")
    clean_ev = dict(clean_ev, fixes=[])
    clean = briefs.build_programme_brief_html([clean_sub], [clean_ev])
    if "No fixes were triggered for this result." not in clean:
        failures.append("a result with no fixes must say so")
    if "Double-check before this goes anywhere" in clean:
        failures.append("no data-quality flags -> no double-check box")
    flagged = copy.deepcopy(ev)
    flagged["data_quality_flags"] = [{"issue": "Baseline and achievement values are identical", "severity": "WARNING"}]
    if "Baseline and achievement values are identical" not in briefs.build_programme_brief_html([sub], [flagged]):
        failures.append("data-quality flags must surface in the double-check box")

    # Deterministic, multi-result, and empty-input safe.
    if html != briefs.build_programme_brief_html([sub], [ev], generated_on="2026-09-20", max_fixes=5):
        failures.append("programme brief is not deterministic")
    two = briefs.build_programme_brief_html([sub, clean_sub], [ev, clean_ev])
    if "Result 1:" not in two or "Result 2:" not in two:
        failures.append("multi-result runs need one section per result")
    if "No scored results" not in briefs.build_programme_brief_html([], []):
        failures.append("empty input should say there is nothing to summarise")

    _fail(failures)
    print("PASS: programme brief — engine values verbatim, fixes ranked and capped, blank owner lines, "
          "flags surfaced, no-fix/empty/multi-result handled, deterministic.")


def run_escaping_and_no_external_assets():
    failures = []
    evil = '<script>alert("x")</script> & "quotes" <img src=x onerror=alert(1)>'
    sub, ev = _scored("weak", result_statement=evil, learning_notes=evil, limitations_notes="line1\nline2 " + evil)
    prog = briefs.build_programme_brief_html([sub], [ev])
    learn = briefs.build_learning_brief_html([sub], [ev])
    for name, html in (("programme", prog), ("learning", learn)):
        if "<script>" in html or "<img src=x" in html or "onerror=alert(1)>" in html:
            failures.append(f"{name} brief let user-authored markup through unescaped")
        if "&lt;script&gt;" not in html:
            failures.append(f"{name} brief should show the escaped user text")
    if "line1<br/>line2" not in learn:
        failures.append("newlines in a reflection should become line breaks")

    # A benign result: no external assets, scripts or network references anywhere in the document.
    ok_sub, ok_ev = _scored("strong")
    for html in (briefs.build_programme_brief_html([ok_sub], [ok_ev]), briefs.build_learning_brief_html([ok_sub], [ok_ev])):
        if re.search(r"<script|<img|<link|src=|href=|https?://", html, re.IGNORECASE):
            failures.append("a brief must be self-contained: no scripts, images, links or URLs")
    _fail(failures)
    print("PASS: escaping — user-authored text can't inject markup; briefs are self-contained (no assets/URLs).")


def run_learning_brief():
    failures = []
    sub, ev = _scored("weak", learning_notes="Follow-up calls raised response rates.\nWe will keep them.",
                      limitations_notes="Small sample in two districts.")

    # Baseline: no optional data -> only the per-result section, with an honest nudge if nothing is written.
    bare_sub, bare_ev = _scored("weak")
    bare = briefs.build_learning_brief_html([bare_sub], [bare_ev])
    for absent in ("What changed since your last attempt", "A gap that keeps coming back",
                   "This month", "Indicators reported inconsistently", "Questions to put to your team"):
        if absent in bare:
            failures.append(f"section {absent!r} must not appear without data behind it")
    if "Nothing written yet." not in bare:
        failures.append("a result with no reflections should get the writing prompt, not invented notes")

    # Reflections are reproduced verbatim, labelled as the user's own words.
    withnotes = briefs.build_learning_brief_html([sub], [ev])
    if ("Follow-up calls raised response rates.<br/>We will keep them." not in withnotes
            or "Small sample in two districts." not in withnotes or "Written by you" not in withnotes):
        failures.append("the user's own reflections must appear verbatim and be labelled as theirs")
    if "Nothing written yet." in withnotes:
        failures.append("the nudge must disappear once reflections exist")

    # Every optional section, populated.
    delta = {"parent_confidence_score": 2.0, "confidence_score": 3.4, "delta_confidence": 1.4,
             "parent_clarity_score": 2.5, "clarity_score": 2.5, "delta_clarity": 0.0,
             "parent_weakest_dimension": "Directness", "weakest_dimension": "Verification"}
    changes = {"cleared": [{"rule_id": "r1", "criterion": "Directness", "rationale": "Add a primary record."}],
               "still_firing": [{"rule_id": "r2", "criterion": "Verification", "rationale": ""}],
               "newly_fired": [{"rule_id": "r3", "criterion": "Recency", "rationale": "Update the evidence date."}],
               "rule_base_changed": True}
    full = briefs.build_learning_brief_html(
        [sub], [ev], generated_on="2026-09-20",
        revision={"delta": delta, "changes": changes},
        streak_dimension="Verification",
        monthly_trend={"month": "2026-09", "n_results": 4, "top_gap": {"dimension": "Recency", "fail_pct": 50.0, "tip": "Date your evidence."}},
        indicator_findings=[{"indicator_name": "Farmers trained", "use_count": 3,
                             "distinct_targets": ["450", "500"], "distinct_baselines": ["10"]}],
        interrogator=[[{"criterion": "Verification", "question": "Who independently reviewed this?", "declined": False},
                       {"criterion": "Recency", "declined": True, "reason": "no question on file"}]])
    for needle in ("What changed since your last attempt", "Confidence: 2.0 to 3.4 (+1.4)", "Clarity: 2.5 to 2.5",
                   "Weakest link: Directness to Verification", "Resolved - Directness.</b> Add a primary record.",
                   "Still open - Verification.", "New issue - Recency.</b> Update the evidence date.",
                   "rule base was updated", "A gap that keeps coming back", "This month's pattern",
                   "Date your evidence.", "Indicators reported inconsistently", "targets recorded: 450, 500",
                   "Questions to put to your team", "Who independently reviewed this?"):
        if needle not in full:
            failures.append(f"populated learning brief is missing {needle!r}")
    if "no question on file" in full:
        failures.append("a declined interrogator item must not be shown (no invented filler)")
    if "baselines recorded: 10" in full:
        failures.append("a single baseline is not an inconsistency and must not be listed")

    # Robust to misaligned/short/None optional inputs.
    briefs.build_learning_brief_html([sub, sub], [ev, ev], interrogator=[[]], revision={"delta": delta, "changes": None},
                                     monthly_trend={"month": "2026-09", "n_results": 1, "top_gap": None},
                                     indicator_findings=[], streak_dimension=None)
    if "No scored results" not in briefs.build_learning_brief_html([], []):
        failures.append("empty input should say there is nothing to summarise")
    if full != briefs.build_learning_brief_html(
            [sub], [ev], generated_on="2026-09-20", revision={"delta": delta, "changes": changes},
            streak_dimension="Verification",
            monthly_trend={"month": "2026-09", "n_results": 4, "top_gap": {"dimension": "Recency", "fail_pct": 50.0, "tip": "Date your evidence."}},
            indicator_findings=[{"indicator_name": "Farmers trained", "use_count": 3,
                                 "distinct_targets": ["450", "500"], "distinct_baselines": ["10"]}],
            interrogator=[[{"criterion": "Verification", "question": "Who independently reviewed this?", "declined": False},
                           {"criterion": "Recency", "declined": True, "reason": "no question on file"}]]):
        failures.append("learning brief is not deterministic")
    _fail(failures)
    print("PASS: learning brief — sections only with real data, reflections verbatim, declined questions dropped, "
          "robust to missing/misaligned inputs, deterministic.")


def run_pdf_conversion():
    """The briefs must survive the app's real HTML->PDF path (xhtml2pdf), not just look right as strings."""
    failures = []
    try:
        from xhtml2pdf import pisa
        import io
    except ImportError:
        print("SKIP: xhtml2pdf not installed here -- PDF conversion not exercised (app falls back to HTML).")
        return
    sub, ev = _scored("weak", learning_notes="Notes with <angle> brackets & ampersands.\nSecond line.")
    for name, html in (
        ("programme", briefs.build_programme_brief_html([sub, sub], [ev, ev], generated_on="2026-09-20")),
        ("learning", briefs.build_learning_brief_html([sub], [ev], generated_on="2026-09-20",
                                                      streak_dimension="Verification")),
    ):
        buf = io.BytesIO()
        result = pisa.CreatePDF(src=html, dest=buf)
        data = buf.getvalue()
        if result.err or not data.startswith(b"%PDF") or len(data) < 1500:
            failures.append(f"{name} brief did not convert to a valid PDF (err={result.err}, {len(data)} bytes)")
    _fail(failures)
    print("PASS: PDF conversion — both briefs convert to a valid PDF through xhtml2pdf.")


if __name__ == "__main__":
    run_programme_brief()
    run_escaping_and_no_external_assets()
    run_learning_brief()
    run_pdf_conversion()
