"""
test_outcomes.py — golden tests for utils/outcomes.py (outcome feedback loop: scheduling a
donor-acceptance follow-up at download time, answering/skipping it on a later visit, and the
admin acceptance-rate-by-band report).

No pytest, no real network calls: utils.outcomes's own SQLAlchemy engine abstraction is the
seam to swap -- an in-memory SQLite engine stands in for the real Supabase Postgres
connection, same approach as test_audits.py/test_crm.py, since the same SQLAlchemy models
work unchanged against either dialect. Run with: python test_outcomes.py
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import utils.outcomes as outcomes


def _fresh_engine():
    engine = create_engine("sqlite:///:memory:")
    outcomes.Base.metadata.create_all(engine)
    return engine


def run_schedule_and_fetch():
    failures = []
    original_get_engine = outcomes._get_engine
    engine = _fresh_engine()
    outcomes._get_engine = lambda: engine
    email = "mel@example.com"
    try:
        outcomes.schedule_followup("IMP-1", email, "readiness_card",
                                    confidence_score=2.4, clarity_score=3.1, score_band="Weak")
        if outcomes.schedule_followup("IMP-2", email, "not_a_real_export_type") is not None:
            pass  # schedule_followup returns None always; verify via row count instead
        with Session(engine) as session:
            count = session.query(outcomes.OutcomeFeedback).count()
        if count != 1:
            failures.append(f"schedule_followup should reject an unrecognized export_type "
                             f"(expected 1 row total, got {count})")

        pending = outcomes.get_pending_followup(email)
        if not pending or pending["ref_id"] != "IMP-1" or pending["export_type"] != "readiness_card":
            failures.append(f"get_pending_followup did not return the scheduled row: {pending}")

        # A different email (different hash) must not see this pending item.
        if outcomes.get_pending_followup("someone_else@example.com") is not None:
            failures.append("get_pending_followup leaked a row across different email hashes")

        # Oldest-pending-first: schedule a second item, confirm the first is still returned.
        outcomes.schedule_followup("IMP-3", email, "audit_excel", score_band="Strong")
        still_first = outcomes.get_pending_followup(email)
        if still_first["ref_id"] != "IMP-1":
            failures.append(f"get_pending_followup should return the oldest pending item, got {still_first}")
    finally:
        outcomes._get_engine = original_get_engine

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: schedule_followup/get_pending_followup — allowlist enforcement, hash "
          "isolation, and oldest-first ordering verified.")


def run_record_and_skip():
    failures = []
    original_get_engine = outcomes._get_engine
    engine = _fresh_engine()
    outcomes._get_engine = lambda: engine
    email = "mel@example.com"
    try:
        outcomes.schedule_followup("IMP-A", email, "readiness_card", score_band="Strong")
        pending = outcomes.get_pending_followup(email)
        fb_id = pending["id"]

        # A different email's hash must not be able to answer this row.
        if outcomes.record_response(fb_id, "attacker@example.com", "Accepted"):
            failures.append("record_response succeeded with the wrong email's hash")
        if outcomes.get_pending_followup(email) is None:
            failures.append("a failed cross-hash record_response should not have consumed the row")

        # An invalid response value must be rejected.
        if outcomes.record_response(fb_id, email, "Definitely maybe"):
            failures.append("record_response accepted a response outside RESPONSE_OPTIONS")

        # The real owner answering correctly should succeed and clear it from pending.
        if not outcomes.record_response(fb_id, email, "Accepted"):
            failures.append("record_response failed for the correct email hash and a valid response")
        if outcomes.get_pending_followup(email) is not None:
            failures.append("an answered row should no longer be returned by get_pending_followup")

        # Answering the same row twice must not succeed (already 'answered', not 'pending').
        if outcomes.record_response(fb_id, email, "Rejected"):
            failures.append("record_response allowed answering an already-answered row a second time")

        # skip_followup: a second item, skipped rather than answered, must also disappear.
        outcomes.schedule_followup("IMP-B", email, "audit_excel", score_band="Weak")
        pending_b = outcomes.get_pending_followup(email)
        if not outcomes.skip_followup(pending_b["id"], email):
            failures.append("skip_followup failed for a valid pending row and matching hash")
        if outcomes.get_pending_followup(email) is not None:
            failures.append("a skipped row should no longer be returned by get_pending_followup")
    finally:
        outcomes._get_engine = original_get_engine

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: record_response/skip_followup — hash-based ownership check, response "
          "validation, and permanent dismissal verified.")


def run_acceptance_stats():
    failures = []
    original_get_engine = outcomes._get_engine
    engine = _fresh_engine()
    outcomes._get_engine = lambda: engine
    try:
        # Strong band: 12 decided (9 accepted, 2 revisions, 1 rejected) + 3 not-yet-submitted
        # -- at/above MIN_BAND_SAMPLE, so a rate should be shown.
        for i in range(9):
            outcomes.schedule_followup(f"S-{i}", f"strong{i}@example.com", "readiness_card", score_band="Strong")
        for i in range(2):
            outcomes.schedule_followup(f"S-r{i}", f"strongr{i}@example.com", "readiness_card", score_band="Strong")
        outcomes.schedule_followup("S-rej", "strongrej@example.com", "readiness_card", score_band="Strong")
        for i in range(3):
            outcomes.schedule_followup(f"S-ny{i}", f"strongny{i}@example.com", "readiness_card", score_band="Strong")

        # Weak band: only 3 decided -- below MIN_BAND_SAMPLE, rate must be withheld (None).
        for i in range(2):
            outcomes.schedule_followup(f"W-{i}", f"weak{i}@example.com", "readiness_card", score_band="Weak")
        outcomes.schedule_followup("W-rej", "weakrej@example.com", "readiness_card", score_band="Weak")

        with Session(engine) as session:
            rows = session.query(outcomes.OutcomeFeedback).all()
            for r in rows:
                if r.ref_id.startswith("S-ny"):
                    r.status, r.response = "answered", "Not yet submitted"
                elif r.ref_id.startswith("S-r") and not r.ref_id.startswith("S-rej"):
                    r.status, r.response = "answered", "Revisions requested"
                elif r.ref_id == "S-rej" or r.ref_id == "W-rej":
                    r.status, r.response = "answered", "Rejected"
                elif r.ref_id.startswith("S-"):
                    r.status, r.response = "answered", "Accepted"
                elif r.ref_id.startswith("W-"):
                    r.status, r.response = "answered", "Accepted"
            session.commit()

        stats = outcomes.compute_acceptance_stats()
        by_band = {s["score_band"]: s for s in stats}

        strong = by_band.get("Strong")
        if not strong:
            failures.append("compute_acceptance_stats missing the 'Strong' band")
        else:
            if strong["n_decided"] != 12:
                failures.append(f"Strong band n_decided expected 12 (9+2+1), got {strong['n_decided']}")
            if strong["n_accepted"] != 9:
                failures.append(f"Strong band n_accepted expected 9, got {strong['n_accepted']}")
            if strong["n_not_yet_submitted"] != 3:
                failures.append(f"Strong band n_not_yet_submitted expected 3, got {strong['n_not_yet_submitted']}")
            if strong["acceptance_rate"] != 75.0:
                failures.append(f"Strong band acceptance_rate expected 75.0 (9/12), got {strong['acceptance_rate']}")

        weak = by_band.get("Weak")
        if not weak:
            failures.append("compute_acceptance_stats missing the 'Weak' band")
        elif weak["acceptance_rate"] is not None:
            failures.append(f"Weak band has only {weak['n_decided']} decided responses "
                             f"(< MIN_BAND_SAMPLE={outcomes.MIN_BAND_SAMPLE}) -- rate should be "
                             f"withheld (None), got {weak['acceptance_rate']}")

        # A still-pending row (never answered/skipped) must not count toward any band's stats.
        outcomes.schedule_followup("S-pending", "strongpending@example.com", "readiness_card", score_band="Strong")
        stats2 = outcomes.compute_acceptance_stats()
        strong2 = next(s for s in stats2 if s["score_band"] == "Strong")
        if strong2["n_decided"] != 12:
            failures.append("a still-pending row was incorrectly counted in compute_acceptance_stats")
    finally:
        outcomes._get_engine = original_get_engine

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: compute_acceptance_stats — decided-only denominator, MIN_BAND_SAMPLE "
          "withholding, and pending-row exclusion verified.")


def run_cited_areas():
    """Donor-reason capture (Fig. 1.4 Feedback stage): which areas the donor raised on a
    revised/rejected report -- ownership, enum-only, dedup, stats, and rule-base guidance."""
    failures = []
    original_get_engine = outcomes._get_engine
    engine = _fresh_engine()
    outcomes._get_engine = lambda: engine
    email = "mel@example.com"
    try:
        def _answered(ref, response, who=email):
            outcomes.schedule_followup(ref, who, "readiness_card", score_band="Weak")
            fb = outcomes.get_pending_followup(who)
            assert fb and fb["ref_id"] == ref, "test setup: expected this ref to be the oldest pending"
            assert outcomes.record_response(fb["id"], who, response)
            return fb["id"]

        rejected_id = _answered("IMP-R1", "Rejected")

        # Wrong email's hash cannot attach areas to someone else's outcome.
        if outcomes.record_cited_areas(rejected_id, "attacker@example.com", ["Directness"]) != 0:
            failures.append("record_cited_areas succeeded with the wrong email's hash")

        # Enum-only: anything outside CITED_AREAS is dropped, duplicates collapse.
        n = outcomes.record_cited_areas(
            rejected_id, email, ["Verification", "Verification", "Recency", "not a real area", "<script>"])
        if n != 2:
            failures.append(f"expected 2 new rows (Verification, Recency), got {n}")
        # A repeat submit adds nothing already stored, but does add a genuinely new area.
        if outcomes.record_cited_areas(rejected_id, email, ["Verification", "Other"]) != 1:
            failures.append("a repeat submit should only add the genuinely new area (Other)")
        with Session(engine) as session:
            stored = sorted(r.area for r in session.query(outcomes.OutcomeCitedArea).all())
        if stored != ["Other", "Recency", "Verification"]:
            failures.append(f"stored areas should be exactly the 3 valid unique ones, got {stored}")

        # Refused unless the outcome is answered AND negative.
        accepted_id = _answered("IMP-A1", "Accepted")
        if outcomes.record_cited_areas(accepted_id, email, ["Scope"]) != 0:
            failures.append("areas must not be recorded against an 'Accepted' outcome")
        outcomes.schedule_followup("IMP-P1", email, "readiness_card")
        pending_id = outcomes.get_pending_followup(email)["id"]
        if outcomes.record_cited_areas(pending_id, email, ["Scope"]) != 0:
            failures.append("areas must not be recorded against a still-pending outcome")
        if outcomes.record_cited_areas(rejected_id, email, []) != 0 or outcomes.record_cited_areas(0, email, ["Scope"]) != 0:
            failures.append("empty areas / missing id should be a no-op")
        outcomes.skip_followup(pending_id, email)

        # Stats: below MIN_BAND_SAMPLE the share is withheld but raw counts show.
        stats = outcomes.compute_cited_area_stats()
        if stats["n_negative_responses"] != 1 or stats["n_with_areas"] != 1:
            failures.append(f"expected 1 negative response / 1 respondent with areas, got {stats}")
        if any(a["share_pct"] is not None for a in stats["areas"]):
            failures.append("share_pct must be withheld below MIN_BAND_SAMPLE respondents")
        if {a["area"]: a["n_cited"] for a in stats["areas"]} != {"Verification": 1, "Recency": 1, "Other": 1}:
            failures.append(f"per-area counts wrong: {stats['areas']}")

        # At MIN_BAND_SAMPLE respondents, shares appear (n_cited / respondents) and sort most-cited first.
        for i in range(outcomes.MIN_BAND_SAMPLE - 1):
            fid = _answered(f"IMP-N{i}", "Revisions requested")
            outcomes.record_cited_areas(fid, email, ["Verification"])
        stats = outcomes.compute_cited_area_stats()
        if stats["n_with_areas"] != outcomes.MIN_BAND_SAMPLE:
            failures.append(f"expected {outcomes.MIN_BAND_SAMPLE} respondents, got {stats['n_with_areas']}")
        top = stats["areas"][0]
        if top["area"] != "Verification" or top["n_cited"] != outcomes.MIN_BAND_SAMPLE or top["share_pct"] != 100.0:
            failures.append(f"Verification should top the list at a 100.0% share, got {top}")
        recency = next(a for a in stats["areas"] if a["area"] == "Recency")
        if recency["share_pct"] != 10.0:
            failures.append(f"Recency cited by 1 of 10 respondents should be 10.0%, got {recency['share_pct']}")

        # No engine / missing table degrade to empty, never raise.
        outcomes._get_engine = lambda: None
        if outcomes.compute_cited_area_stats() != {"n_negative_responses": 0, "n_with_areas": 0, "areas": []}:
            failures.append("no engine should give the all-zero stats shape")
        if outcomes.record_cited_areas(rejected_id, email, ["Scope"]) != 0:
            failures.append("no engine should record 0 rows, not raise")
        bare = create_engine("sqlite:///:memory:")  # engine with NO tables at all
        outcomes._get_engine = lambda: bare
        if outcomes.compute_cited_area_stats()["areas"] != [] or outcomes.record_cited_areas(1, email, ["Scope"]) != 0:
            failures.append("a missing table must degrade to empty/0, not raise")
    finally:
        outcomes._get_engine = original_get_engine

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: donor-cited areas -- hash ownership, enum-only + dedup, negative-outcome-only, "
          "MIN_BAND_SAMPLE share gate, ordering, and missing-table degradation verified.")


def run_cited_area_vocabulary_and_guidance():
    failures = []
    import os
    import re
    import evaluator
    import utils.inference as inference

    # The plain-language vocabulary must cover exactly the 8 real criteria plus "Other" -- and
    # match 0059's CHECK constraint, so a renamed criterion can't silently desync the three.
    expected = set(evaluator.DIMENSION_MAP) | {"Other"}
    if set(outcomes.CITED_AREAS) != expected:
        failures.append(f"CITED_AREAS drifted from evaluator.DIMENSION_MAP: {set(outcomes.CITED_AREAS) ^ expected}")
    sql_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "supabase", "migrations",
                            "0059_outcome_cited_areas.sql")
    with open(sql_path, encoding="utf-8") as f:
        sql = f.read()
    check_body = sql.split("check (area in (")[1].split("))")[0]
    in_check = set(re.findall(r"'(\w+)'", check_body))
    if in_check != set(outcomes.CITED_AREAS):
        failures.append(f"0059's CHECK constraint {sorted(in_check)} != CITED_AREAS {sorted(outcomes.CITED_AREAS)}")

    # Guidance comes straight from the real rule base -- every criterion has rules, order is kept.
    guidance = outcomes.guidance_for_cited_areas(["Verification", "Recency", "Verification", "Other", "bogus"])
    if [g["area"] for g in guidance] != ["Verification", "Recency"]:
        failures.append(f"expected [Verification, Recency] (deduped; Other/bogus dropped), got {[g['area'] for g in guidance]}")
    rationales = {" ".join(str(r.get("rationale")).split()) for r in inference.load_rule_base()}
    for g in guidance:
        for rule in g["rules"]:
            if rule["rationale"] not in rationales:
                failures.append(f"guidance text not from the rule base (fabricated?): {rule['rationale'][:60]!r}")
    for criterion in evaluator.DIMENSION_MAP:
        if not outcomes.guidance_for_cited_areas([criterion]):
            failures.append(f"no rule-base guidance for criterion {criterion!r}")
    if len(outcomes.guidance_for_cited_areas(["Directness"], max_rules_per_area=1)[0]["rules"]) != 1:
        failures.append("max_rules_per_area not respected")
    if outcomes.guidance_for_cited_areas([]) != [] or outcomes.guidance_for_cited_areas(None) != []:
        failures.append("empty/None areas should yield no guidance")

    # A missing/unreadable rule base degrades to no guidance, never raises.
    real_load = inference.load_rule_base
    inference.load_rule_base = lambda: (_ for _ in ()).throw(RuntimeError("rules dir gone"))
    try:
        if outcomes.guidance_for_cited_areas(["Verification"]) != []:
            failures.append("a failing rule-base load should yield no guidance")
    finally:
        inference.load_rule_base = real_load

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: cited-area vocabulary in sync with DIMENSION_MAP and 0059's CHECK; guidance is verbatim "
          "rule-base text, deduped, capped, and degrades to nothing.")


if __name__ == "__main__":
    run_schedule_and_fetch()
    run_record_and_skip()
    run_acceptance_stats()
    run_cited_areas()
    run_cited_area_vocabulary_and_guidance()
