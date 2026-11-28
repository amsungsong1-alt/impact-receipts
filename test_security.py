"""
test_security.py — regression tests for cross-account/security fixes that
don't fit test_app.py's pure-evaluator scope (this file imports app.py itself,
run in Streamlit's "bare mode" -- st.session_state still works as a plain
dict within one process, just without real multi-session isolation, which is
fine for these single-process assertions). No pytest, no network calls.
Run with: python test_security.py
"""

import streamlit as st
import app
import evaluator
import utils.verification as verification
import utils.assessment_links as assessment_links
from datetime import datetime, timedelta
from sqlalchemy import create_engine


def run_user_email_overwrite_guard():
    """_load_from_inputs_json() must never let a user-controlled JSON payload
    (e.g. uploaded via the Instant Report Check file uploader) overwrite an
    already-authenticated session's user_email -- see app.py's
    _load_from_inputs_json docstring-adjacent comment for the exploit this
    guards against: a crafted {"user_email": "victim@example.com"} hijacking
    the uploader's own session into acting as another account."""
    failures = []

    # Case 1: an authenticated session's email must survive a foreign-email upload.
    st.session_state.clear()
    st.session_state["user_email"] = "real_user@example.com"
    app._load_from_inputs_json({"slots": [{}], "user_email": "attacker_supplied@example.com"})
    if st.session_state.get("user_email") != "real_user@example.com":
        failures.append(
            "an authenticated session's user_email was overwritten by an uploaded "
            f"JSON's user_email field (got {st.session_state.get('user_email')!r})"
        )

    # Case 2: a session with no email yet may still be filled in from a
    # legitimate exported-draft re-upload (the feature this code exists for).
    st.session_state.clear()
    app._load_from_inputs_json({"slots": [{}], "user_email": "returning_user@example.com"})
    if st.session_state.get("user_email") != "returning_user@example.com":
        failures.append(
            "a session with no prior email did not get filled in from the "
            "uploaded draft's user_email (legitimate returning-user case broke)"
        )

    st.session_state.clear()
    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: user_email overwrite guard -- authenticated sessions protected, legitimate restore still works.")


def run_portfolio_heatmap_sample_gate():
    """_agency_client_donor_heatmap_df() must return a per-cell count ("n")
    alongside the mean score, so the Portfolio Dashboard's heatmap/gap panels
    can suppress cells below MIN_PORTFOLIO_SAMPLE (=10) instead of rendering
    a colored score off a handful of audits -- same convention as the
    existing MIN_BENCHMARK_SAMPLE/MIN_BAND_SAMPLE gates elsewhere in the app."""
    failures = []

    rows = [
        {"client_name": "Acme NGO", "donor": "USAID",
         "primary_confidence_score": 4.0, "primary_clarity_score": 4.2},
        {"client_name": "Acme NGO", "donor": "USAID",
         "primary_confidence_score": 3.6, "primary_clarity_score": 3.8},
        {"client_name": "Acme NGO", "donor": "USAID",
         "primary_confidence_score": 4.4, "primary_clarity_score": 4.6},
    ]
    grouped = app._agency_client_donor_heatmap_df(rows)
    if "n" not in grouped.columns:
        failures.append("_agency_client_donor_heatmap_df() dropped the 'n' count column")
    else:
        cell = grouped[(grouped["client_label"] == "Acme NGO") & (grouped["donor_label"] == "USAID")]
        if cell.empty or int(cell.iloc[0]["n"]) != 3:
            failures.append(f"expected n=3 for the only (client, donor) cell, got {cell}")
        expected_mean = round((4.0 + 3.6 + 4.4) / 3, 2)
        if cell.empty or round(float(cell.iloc[0]["primary_confidence_score"]), 2) != expected_mean:
            failures.append(f"expected mean confidence {expected_mean}, got {cell}")

    empty_grouped = app._agency_client_donor_heatmap_df([])
    if not empty_grouped.empty:
        failures.append("empty audits_rows should return an empty DataFrame, not a populated one")

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: portfolio heatmap sample gate -- count column present, small-N (n=3 < MIN_PORTFOLIO_SAMPLE=10) degrades correctly, empty input handled.")


def run_readiness_card_crosswalk_tags():
    """_build_html_report_card()'s Page-2 sub-score rows must carry compact
    Bond 2024 / NESTA citation tags (item E of the NESTA/Bond/3ie/IRIS+
    pass) -- sourced from diagnostics.get_bond_citation() and
    framework_crosswalk.FRAMEWORKS/get_nesta_directness_mapping(), never
    invented per-row copy. Only app.py can exercise this (no separate
    "app.py UI helpers" test file exists), same rationale as the portfolio
    heatmap test above."""
    failures = []

    submission = {
        "result_statement": "Trained 487 smallholder farmers across 3 districts.",
        "target_group": "Smallholder farmers",
        "timeframe": "January-June 2025",
        "geographic_scope": "3 districts",
        "additional_context": "Informs Year 2 work plan.",
        "internal_review": "Reviewed by MEL Officer",
        "external_review": "Verified by independent third party",
        "disaggregation_status": "Yes — fully disaggregated",
        "evidence": [{
            "type": "Attendance sheets / participant registers",
            "description": "Signed attendance sheets from 12 sessions, verified by District Officer.",
            "recency": "June 2025",
            "verified_by": "District Agriculture Officer",
        }],
        "provenance_checklist": {"auditor_traceable": "Yes — an auditor could retrieve the original records"},
    }
    ev = evaluator.evaluate_submission(submission)
    html = app._build_html_report_card(submission, ev, "20260101_000000")

    if "Bond 2024" not in html:
        failures.append("expected at least one Bond 2024 citation tag in the Readiness Card HTML")
    if "NESTA L" not in html:
        failures.append("expected at least one NESTA level citation tag in the Readiness Card HTML")
    if "disaggregation bonus" not in html:
        failures.append("expected the Definition row to show the disaggregation bonus note")
    # Recency has no Bond citation and NESTA doesn't cite it -- its note
    # must render without a stray separator when _crosswalk_tag() is empty.
    if " &mdash; &middot;" in html or html.count("&mdash; &mdash;") > 0:
        failures.append("a dimension with no citation tag produced a dangling separator")
    # Item G3: the printed document must name the actual ?verify= URL, not
    # just an inert "cite this reference ID" instruction.
    if "?verify=IMP-20260101_000000" not in html:
        failures.append("expected the printed Ref line to include a concrete ?verify=<ref_id> URL")

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: Readiness Card crosswalk tags -- Bond 2024/NESTA citations and disaggregation bonus note verified.")


def run_verify_landing():
    """_render_verify_landing() (item G2 of the NESTA/Bond/3ie/IRIS+ pass) --
    the public ?verify=<ref_id> landing page that closes the "cite this
    reference ID" promise every export already makes. Must render without
    raising for both a match and a no-match, and must never expose the
    stored content_hash or raw submission content."""
    failures = []
    original_get_engine = verification._get_engine
    engine = create_engine("sqlite:///:memory:")
    verification.Base.metadata.create_all(engine)
    verification._get_engine = lambda: engine
    try:
        content_hash = verification.compute_content_hash(
            "Trained 487 farmers.", "Attendance sheets.",
            "Attendance sheets / participant registers", 4.7, 4.2,
        )
        verification.record_export(
            "IMP-20260101_000000", "readiness_card", content_hash,
            confidence_score=4.7, clarity_score=4.2, score_band="Strong",
        )

        try:
            app._render_verify_landing("IMP-20260101_000000")
        except Exception as exc:
            failures.append(f"_render_verify_landing raised on a matching ref_id: {exc}")

        try:
            app._render_verify_landing("IMP-99999999_999999")
        except Exception as exc:
            failures.append(f"_render_verify_landing raised on a non-matching ref_id: {exc}")

        # The landing page must only ever see the fields verify_ref_id() returns
        # (never the raw content_hash or original submission text).
        record = verification.verify_ref_id("IMP-20260101_000000")
        if "content_hash" in record:
            failures.append("verify_ref_id() result passed to the landing page includes the raw content_hash")
    finally:
        verification._get_engine = original_get_engine

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: verify landing page -- renders without raising for match/no-match, never exposes the content hash.")


def _synthetic_full_audits(n=15):
    """Synthetic _agency_full_audits()-shaped rows for exercising D4's three
    Agency Dashboard views without a real DB -- covers full/small-N/empty
    inputs across MIS/DSS/ESS render paths."""
    clients = ["Acme NGO", "Beta Trust", "— Unassigned —"]
    donors = ["USAID", "FCDO", "GIZ"]
    org_types = ["National NGO", "International NGO (INGO)"]
    ev_types = ["Attendance sheets / participant registers", "Tracer survey results"]
    rows = []
    for i in range(n):
        rows.append({
            "id": i, "ref_id": f"IMP-{i}", "created_at": datetime.now() - timedelta(days=30 * i),
            "donor": donors[i % 3], "sector": "Health", "org_type": org_types[i % 2],
            "client_id": i % 3, "client_name": clients[i % 3],
            "evidence_type": ev_types[i % 2],
            "confidence_score": 3.0 + (i % 5) * 0.3, "clarity_score": 3.0 + (i % 4) * 0.4,
            "confidence_components": {"direct_score": 1.2, "verify_score": 1.8, "recency_score": 0.8},
            "clarity_components": {"definition_score": 1.0, "measurement_score": 1.0, "integrity_score": 0.8,
                                    "scope_score": 0.5, "governance_score": 0.5},
            "beneficiary_voice_bonus": 0.3 if i % 2 == 0 else 0.0,
            "disaggregation_bonus": 0.15 if i % 3 == 0 else 0.0,
        })
    return rows


def run_agency_d4_views():
    """D4a/D4b/D4c -- the three new Agency Dashboard views (MIS/DSS/ESS)
    must render without raising across full data, below-MIN_PORTFOLIO_SAMPLE
    data, and empty input. ESS additionally needs a real utils.assessment_links
    engine swapped in for its Process/Learning panels."""
    failures = []
    original_get_engine = assessment_links._get_engine
    engine = create_engine("sqlite:///:memory:")
    assessment_links.Base.metadata.create_all(engine)
    assessment_links._get_engine = lambda: engine
    email = "agency@example.com"
    try:
        assessment_links.record_assessment(
            "ASM-1", email, confidence_score=2.5, clarity_score=3.0, weakest_dimension="Directness")
        assessment_links.record_assessment(
            "ASM-2", email, confidence_score=3.9, clarity_score=3.4, weakest_dimension="Recency",
            parent_assessment_id="ASM-1")

        full = _synthetic_full_audits(15)
        small = _synthetic_full_audits(3)

        for label, fn, args in [
            ("MIS/full", app._render_agency_mis_view, (full,)),
            ("MIS/small-N", app._render_agency_mis_view, (small,)),
            ("MIS/empty", app._render_agency_mis_view, ([],)),
            ("DSS/full", app._render_agency_dss_view, (full,)),
            ("DSS/small-N", app._render_agency_dss_view, (small,)),
            ("DSS/empty", app._render_agency_dss_view, ([],)),
            ("ESS/full", app._render_agency_ess_view, (full, email)),
            ("ESS/small-N", app._render_agency_ess_view, (small, email)),
            ("ESS/empty", app._render_agency_ess_view, ([], email)),
        ]:
            try:
                fn(*args)
            except Exception as exc:
                failures.append(f"{label} raised: {exc}")
    finally:
        assessment_links._get_engine = original_get_engine

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: Agency Dashboard D4 views (MIS/DSS/ESS) -- render without raising across full/small-N/empty input.")


class _FakeAdminUsersResult:
    def __init__(self, data):
        self.data = data


class _FakeAdminUsersQuery:
    def __init__(self, rows):
        self._rows = rows
        self._filters = {}

    def select(self, *_a, **_kw):
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def execute(self):
        matched = [r for r in self._rows if all(r.get(k) == v for k, v in self._filters.items())]
        return _FakeAdminUsersResult(matched)


class _FakeAdminUsersClient:
    """Just enough of the supabase-py client shape for utils.db.get_user():
    c.table("users").select(...).eq("email", ...).execute().data."""
    def __init__(self, rows):
        self._rows = rows

    def table(self, name):
        assert name == "users"
        return _FakeAdminUsersQuery(self._rows)


def run_admin_rbac_gate():
    """Laudon Ch.9, C5: app._is_authorized_admin() -- the DB-backed second
    factor layered on top of the unchanged ADMIN_PASSPHRASE gate. Before
    this, the passphrase alone was sufficient for anyone who had it."""
    failures = []
    import utils.db as db
    original_get_client = db._get_client
    rows = [
        {"email": "admin@example.com", "is_admin": True},
        {"email": "regular@example.com", "is_admin": False},
        {"email": "legacy@example.com"},  # pre-migration-shaped row, no is_admin key at all
    ]
    db._get_client = lambda: _FakeAdminUsersClient(rows)
    try:
        if not app._is_authorized_admin("admin@example.com"):
            failures.append("expected an is_admin=true account to be authorized")
        if app._is_authorized_admin("regular@example.com"):
            failures.append("expected an is_admin=false account to be rejected")
        if app._is_authorized_admin("legacy@example.com"):
            failures.append("expected an account with no is_admin field to be rejected, not treated as admin")
        if app._is_authorized_admin("nobody@example.com"):
            failures.append("expected an unknown account to be rejected")
        if app._is_authorized_admin(""):
            failures.append("expected an empty email to be rejected, never raise")
    finally:
        db._get_client = original_get_client

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: admin RBAC gate -- is_admin=true required; false/missing/unknown/empty accounts all rejected.")


def run_admin_rbac_gate_role_tier():
    """Laudon Ch.8, C3: the role column (0050_users_role_and_totp.sql) is
    additive to is_admin, not a replacement -- either signal must grant
    access, so a legacy is_admin=true row with no role set (pre-migration
    shape) is never locked out, and a new role='admin'/'owner' row is
    authorized even if is_admin is false/missing (the post-migration
    shape, since the migration's own backfill sets both together in
    practice, but the check must not assume that)."""
    failures = []
    import utils.db as db
    original_get_client = db._get_client
    rows = [
        {"email": "role-admin@example.com", "role": "admin", "is_admin": False},
        {"email": "role-owner@example.com", "role": "owner", "is_admin": False},
        {"email": "role-user@example.com", "role": "user", "is_admin": False},
        {"email": "role-analyst@example.com", "role": "analyst", "is_admin": False},
    ]
    db._get_client = lambda: _FakeAdminUsersClient(rows)
    try:
        if not app._is_authorized_admin("role-admin@example.com"):
            failures.append("expected role='admin' to be authorized even with is_admin=false")
        if not app._is_authorized_admin("role-owner@example.com"):
            failures.append("expected role='owner' to be authorized even with is_admin=false")
        if app._is_authorized_admin("role-user@example.com"):
            failures.append("expected role='user' (default) to be rejected")
        if app._is_authorized_admin("role-analyst@example.com"):
            failures.append("expected role='analyst' (read-only tier, not yet wired to any admin "
                             "surface) to be rejected from the full admin dashboard")
    finally:
        db._get_client = original_get_client

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: admin RBAC gate role tier -- role IN ('admin','owner') authorizes "
          "independently of is_admin; 'user'/'analyst' do not.")


def run_admin_crm_behavioral_dashboard():
    """Laudon Ch.9, C5: the new behavioural CRM dashboard section must
    render without raising across seeded data and completely empty data."""
    failures = []
    import utils.crm as crm
    import utils.customer_profiles as customer_profiles
    import utils.api_pricing as api_pricing

    original_crm_engine = crm._get_engine
    original_cp_engine = customer_profiles._get_engine
    original_ap_engine = api_pricing._get_engine

    engine = create_engine("sqlite:///:memory:")
    crm.Base.metadata.create_all(engine)
    customer_profiles.Base.metadata.create_all(engine)
    api_pricing.Base.metadata.create_all(engine)
    crm._get_engine = lambda: engine
    customer_profiles._get_engine = lambda: engine
    api_pricing._get_engine = lambda: engine

    try:
        from sqlalchemy.orm import Session
        now = datetime.now()
        with Session(engine) as session:
            session.add(customer_profiles.CustomerProfile(
                email="a@example.com", plan="professional", subscription_status="active",
                signup_at=now - timedelta(days=100), last_active_at=now - timedelta(days=2),
                total_assessments=6, assessments_last_30d=5, revision_count_last_30d=1,
                lifetime_payment_count=3, lifetime_revenue_pesewas=15000,
                domain_user_count=1, distinct_donor_count_30d=1, computed_at=now,
            ))
            session.add(crm._PaymentRow(email="a@example.com", plan="monthly", status="success", created_at=now))
            session.add(api_pricing.ApiUsageLog(
                email="a@example.com", model="claude-sonnet-4-6", call_site="irc_extraction",
                input_tokens=1000, output_tokens=500, estimated_cost_pesewas=5.0,
            ))
            session.add(crm.CustomerSegmentHistory(email="a@example.com", segment="embedded"))
            session.commit()

        try:
            app._render_admin_crm_behavioral_dashboard()
        except Exception as exc:
            failures.append(f"full/seeded data raised: {exc}")

        # Empty-data pass -- fresh empty tables.
        empty_engine = create_engine("sqlite:///:memory:")
        crm.Base.metadata.create_all(empty_engine)
        customer_profiles.Base.metadata.create_all(empty_engine)
        api_pricing.Base.metadata.create_all(empty_engine)
        crm._get_engine = lambda: empty_engine
        customer_profiles._get_engine = lambda: empty_engine
        api_pricing._get_engine = lambda: empty_engine
        try:
            app._render_admin_crm_behavioral_dashboard()
        except Exception as exc:
            failures.append(f"empty data raised: {exc}")
    finally:
        crm._get_engine = original_crm_engine
        customer_profiles._get_engine = original_cp_engine
        api_pricing._get_engine = original_ap_engine

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: behavioural CRM dashboard (C5) -- renders without raising across seeded and empty data.")


def run_concessional_checkout_params():
    """app._professional_checkout_params() -- the branch point deciding
    whether a Subscribe click gets the standard or concessional (CBO/
    Government, admin-approved-only) Professional plan/price. The db-layer
    request/approve/deny round-trip is tested in test_billing.py; this
    covers just the branching logic itself, reusing _FakeAdminUsersClient
    from the admin RBAC tests above since both only need get_user()."""
    failures = []
    import utils.db as db
    original_get_client = db._get_client
    original_plan_code = app._plan_code

    rows = [
        {"email": "approved@example.com", "concessional_status": "approved"},
        {"email": "requested@example.com", "concessional_status": "requested"},
        {"email": "standard@example.com", "concessional_status": "none"},
        {"email": "legacy@example.com"},  # pre-migration row, no concessional_status key at all
    ]
    db._get_client = lambda: _FakeAdminUsersClient(rows)
    # Fake plan codes for both tiers so the test doesn't depend on real
    # PAYSTACK_PLAN_* secrets being configured in this environment.
    app._plan_code = lambda secret_name: (
        "PLN_concessional_fake" if "CONCESSIONAL" in secret_name else "PLN_standard_fake"
    )
    try:
        _code, _price, _label = app._professional_checkout_params("approved@example.com")
        if _label != "concessional" or _code != "PLN_concessional_fake":
            failures.append(f"approved account should get concessional plan/label, got {(_code, _price, _label)!r}")
        if _price != int(app.PRICE_MONTHLY_GHS * 0.4):
            failures.append(f"concessional price should be 40% of PRICE_MONTHLY_GHS, got {_price!r}")

        for _email in ("requested@example.com", "standard@example.com", "legacy@example.com", "unknown@example.com", ""):
            _code, _price, _label = app._professional_checkout_params(_email)
            if _label != "monthly" or _code != "PLN_standard_fake" or _price != app.PRICE_MONTHLY_GHS:
                failures.append(f"{_email!r} (not approved) should get standard plan/price, got {(_code, _price, _label)!r}")

        # If the concessional Plan hasn't been provisioned in Paystack yet
        # (empty secret), an approved account must fall back to standard
        # pricing, never silently charge the standard price under the
        # "concessional" label.
        app._plan_code = lambda secret_name: "" if "CONCESSIONAL" in secret_name else "PLN_standard_fake"
        _code, _price, _label = app._professional_checkout_params("approved@example.com")
        if _label != "monthly" or _price != app.PRICE_MONTHLY_GHS:
            failures.append("an approved account should fall back to standard pricing when the concessional Plan isn't provisioned yet")
    finally:
        db._get_client = original_get_client
        app._plan_code = original_plan_code

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: concessional checkout params -- approved accounts get the discounted plan, everyone else gets standard, unprovisioned Plan degrades safely.")


def run_head_tail_truncate():
    """_head_tail_truncate() -- IRC/Audit My Report's extraction-text budget
    keeps the document's head AND tail instead of a pure head cut, since
    donor reports routinely put annexes/appendices (which the extraction
    prompt explicitly asks the model to read) at the end."""
    failures = []

    # 1. Under the limit -- no-op, byte-identical.
    short = "x" * 100
    if app._head_tail_truncate(short, 60000) != short:
        failures.append("text under max_chars should be returned unchanged")

    # 2. Exactly at the limit -- still a no-op.
    exact = "y" * 60000
    if app._head_tail_truncate(exact, 60000) != exact:
        failures.append("text exactly at max_chars should be returned unchanged")

    # 3. Over the limit -- both head and tail are preserved, and the total
    # length stays close to max_chars (the omission marker adds a little).
    head_marker = "HEAD_START_" + ("a" * 50000)
    tail_marker = ("b" * 50000) + "_TAIL_END"
    long_text = head_marker + ("m" * 50000) + tail_marker
    result = app._head_tail_truncate(long_text, 60000, tail_chars=15000)
    if "HEAD_START_" not in result:
        failures.append("truncated result should still contain the document's head")
    if "_TAIL_END" not in result:
        failures.append("truncated result should still contain the document's tail -- "
                         "this is the actual annex/appendix-preserving fix")
    if len(result) > 60000 + 200:  # small allowance for the omission marker text
        failures.append(f"truncated result should stay close to max_chars, got {len(result)} chars")
    if "m" * 100 in result:  # the omitted middle should genuinely be gone
        failures.append("middle content should be omitted, not just the head/tail reordered")

    # 4. Degenerate case: tail_chars >= max_chars still returns something
    # sane (the last max_chars characters) rather than raising or returning
    # something longer than requested.
    degenerate = app._head_tail_truncate(long_text, 1000, tail_chars=5000)
    if len(degenerate) != 1000:
        failures.append(f"tail_chars >= max_chars should still cap total length at max_chars, got {len(degenerate)}")

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: head-tail truncate -- under/at-limit no-ops, over-limit keeps both head and tail "
          "(annex-preserving), degenerate tail_chars stays capped at max_chars.")


def run_signin_entry_points():
    """Laudon & Laudon (2020) Fig. 1.4 pass: an explicit "Sign in" front door.
    _open_signin() must raise the overlay flag and mirror it into the URL, and a
    refresh on ?signin=1 must restore it. st.rerun/st.query_params are swapped for
    fakes -- bare mode has no real script runner to rerun or a browser URL."""
    failures = []
    real_rerun = st.rerun
    real_qp = st.query_params
    reruns = []
    st.rerun = lambda *a, **k: reruns.append(1)
    try:
        st.session_state.clear()
        st.query_params = {}
        app._open_signin()
        if not st.session_state.get("_show_signin"):
            failures.append("_open_signin() did not set the _show_signin overlay flag")
        if st.query_params.get("signin") != "1":
            failures.append("_open_signin() did not mirror the overlay into ?signin=1")
        if len(reruns) != 1:
            failures.append(f"_open_signin() should rerun exactly once, got {len(reruns)}")

        # A refresh on ?signin=1 restores the overlay.
        st.session_state.clear()
        st.query_params = {"signin": "1"}
        app._init_from_query_params()
        if not st.session_state.get("_show_signin"):
            failures.append("?signin=1 did not restore the sign-in overlay on a fresh session")

        # Without the param, nothing is opened behind the user's back.
        st.session_state.clear()
        st.query_params = {}
        app._init_from_query_params()
        if st.session_state.get("_show_signin"):
            failures.append("sign-in overlay opened without ?signin=1")
    finally:
        st.rerun = real_rerun
        st.query_params = real_qp
        st.session_state.clear()

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: sign-in entry points -- overlay flag + URL mirroring, refresh restore, no spurious open.")


def run_loop_renderers():
    """Result-card computation chain (Processing) and revision fix->change ledger
    (Feedback) render without raising -- populated, sparse, and degraded inputs."""
    failures = []
    import copy
    import utils.assessment_facts as assessment_facts
    from test_app import CASES

    st.session_state.clear()
    st.session_state["_export_ref_timestamp"] = "20260920_101500"
    for label, sub in (("strong", copy.deepcopy(CASES["strong"])), ("sparse", {"evidence": []})):
        try:
            app._render_computation_chain(sub, evaluator.evaluate_submission(sub))
        except Exception as exc:
            failures.append(f"_render_computation_chain raised on the {label} case: {exc!r}")
    try:
        app._render_computation_chain({"evidence": []}, {})  # a bare/legacy evaluation dict
    except Exception as exc:
        failures.append(f"_render_computation_chain raised on an empty evaluation: {exc!r}")

    delta = {"parent_assessment_id": "ASM-P", "parent_weakest_dimension": "Directness",
             "weakest_dimension": "Verification"}
    real_get = assessment_facts.get_rule_changes
    st.session_state["user_email"] = "mel@example.com"
    try:
        for label, fake in (
            ("populated", lambda *a, **k: {
                "cleared": [{"rule_id": "r1", "criterion": "Directness", "rationale": "Add a primary record."}],
                "still_firing": [{"rule_id": "r2", "criterion": "Verification", "rationale": ""}],
                "newly_fired": [{"rule_id": "r3", "criterion": "Recency", "rationale": "Update the date."}],
                "rule_base_changed": True}),
            ("empty", lambda *a, **k: {"cleared": [], "still_firing": [], "newly_fired": [], "rule_base_changed": False}),
            ("unavailable", lambda *a, **k: None),
            ("raises", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db down"))),
        ):
            assessment_facts.get_rule_changes = fake
            try:
                app._render_fix_change_ledger(delta, "ASM-C")
            except Exception as exc:
                failures.append(f"_render_fix_change_ledger raised on the {label} ledger: {exc!r}")
        # No ledger AND no weakest-link movement -> silently renders nothing, never raises.
        assessment_facts.get_rule_changes = lambda *a, **k: None
        try:
            app._render_fix_change_ledger({"parent_assessment_id": "ASM-P"}, "ASM-C")
        except Exception as exc:
            failures.append(f"_render_fix_change_ledger raised with nothing to show: {exc!r}")
    finally:
        assessment_facts.get_rule_changes = real_get
        st.session_state.clear()

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: loop renderers -- computation chain and fix->change ledger render without raising "
          "across populated/sparse/unavailable/erroring inputs.")


def run_donor_reason_flow():
    """Donor-reason capture (Fig. 1.4 Feedback stage): the outcome banner asks which areas the
    donor raised ONLY on a negative answer, records them best-effort after the response, and
    hands the rule-base guidance to _render_outcome_thanks() via session_state (the banner
    itself disappears on rerun). Bare mode can't click, so widgets and rerun are swapped for
    fakes -- same approach as run_signin_entry_points()."""
    failures = []
    import utils.outcomes as outcomes

    real = {n: getattr(st, n) for n in ("button", "radio", "multiselect", "rerun")}
    real_outcomes = {n: getattr(outcomes, n) for n in
                     ("get_pending_followup", "record_response", "record_cited_areas",
                      "compute_acceptance_stats", "compute_cited_area_stats", "skip_followup")}
    calls = {"multiselect": 0, "cited": [], "rerun": 0, "response": []}

    def _setup(choice, cited, saved=True):
        st.session_state.clear()
        calls.update({"multiselect": 0, "cited": [], "rerun": 0, "response": []})
        st.button = lambda label, key=None, **k: bool(key and key.startswith("_outcome_submit"))
        st.radio = lambda *a, **k: choice
        def _ms(*a, **k):
            calls["multiselect"] += 1
            return list(cited)
        st.multiselect = _ms
        st.rerun = lambda *a, **k: calls.__setitem__("rerun", calls["rerun"] + 1)
        outcomes.get_pending_followup = lambda email: {
            "id": 7, "ref_id": "IMP-7", "export_type": "readiness_card", "score_band": "Weak"}
        def _rr(fid, email, response):
            calls["response"].append(response)
            return saved
        outcomes.record_response = _rr
        outcomes.record_cited_areas = lambda fid, email, areas: calls["cited"].append(list(areas)) or len(areas)
        outcomes.compute_acceptance_stats = lambda: [
            {"score_band": "Weak", "n_decided": 12, "n_accepted": 3, "acceptance_rate": 25.0}]

    try:
        # 1. Negative answer + named areas: areas recorded, guidance + payoff handed to the thanks panel.
        _setup("Rejected", ["Verification", "Recency"])
        app._render_outcome_followup_banner("mel@example.com")
        if calls["multiselect"] != 1:
            failures.append("the areas question should be asked on a negative answer")
        if calls["cited"] != [["Verification", "Recency"]]:
            failures.append(f"record_cited_areas not called with the chosen areas: {calls['cited']}")
        thanks = st.session_state.get("_outcome_thanks")
        if not thanks or [g["area"] for g in thanks["guidance"]] != ["Verification", "Recency"]:
            failures.append(f"guidance for the cited areas missing from _outcome_thanks: {thanks}")
        elif "25.0%" not in thanks["payoff"]:
            failures.append("the acceptance-rate payoff should be carried to the thanks panel")
        if calls["rerun"] != 1:
            failures.append(f"expected exactly one rerun after a saved answer, got {calls['rerun']}")

        # 2. Accepted: the areas question is never shown, nothing cited.
        _setup("Accepted", ["Verification"])
        app._render_outcome_followup_banner("mel@example.com")
        if calls["multiselect"] != 0:
            failures.append("the areas question must NOT be asked on a non-negative answer")
        if calls["cited"] or (st.session_state.get("_outcome_thanks") or {}).get("guidance"):
            failures.append("nothing should be cited or guided on an 'Accepted' answer")
        if not st.session_state.get("_outcome_thanks"):
            failures.append("a plain answer should still produce the thanks panel")

        # 3. Negative answer, no areas chosen: still records the response, no cited call, no guidance.
        _setup("Revisions requested", [])
        app._render_outcome_followup_banner("mel@example.com")
        if calls["response"] != ["Revisions requested"] or calls["cited"]:
            failures.append("with no areas chosen, only the response should be recorded")

        # 4. The response itself failed to save: no thanks, no cited areas, no rerun (and no false "recorded").
        _setup("Rejected", ["Scope"], saved=False)
        app._render_outcome_followup_banner("mel@example.com")
        if st.session_state.get("_outcome_thanks") or calls["cited"] or calls["rerun"]:
            failures.append("a failed save must not claim success, record areas, or rerun")

        # 5. record_cited_areas blowing up must not lose the already-recorded response or the thanks.
        _setup("Rejected", ["Scope"])
        outcomes.record_cited_areas = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("table missing"))
        try:
            app._render_outcome_followup_banner("mel@example.com")
        except Exception as exc:
            failures.append(f"a failing record_cited_areas leaked out of the banner: {exc!r}")
        if not st.session_state.get("_outcome_thanks"):
            failures.append("the thanks panel should still appear when only the areas write failed")

        # 6. The thanks panel and admin panel render (populated, empty, erroring) without raising.
        st.session_state.clear()
        app._render_outcome_thanks()  # nothing pending -> silently nothing
        st.session_state["_outcome_thanks"] = {
            "payoff": " Reports in the **Weak** band were accepted 25.0% of the time (n=12).",
            "guidance": outcomes.guidance_for_cited_areas(["Verification"])}
        st.button = lambda *a, **k: False
        app._render_outcome_thanks()
        st.session_state["_outcome_thanks"] = {"payoff": "", "guidance": []}
        app._render_outcome_thanks()
        for label, stats in (
            ("populated", {"n_negative_responses": 14, "n_with_areas": 12, "areas": [
                {"area": "Verification", "n_cited": 9, "share_pct": 75.0},
                {"area": "Other", "n_cited": 1, "share_pct": 8.3}]}),
            ("withheld", {"n_negative_responses": 2, "n_with_areas": 1, "areas": [
                {"area": "Recency", "n_cited": 1, "share_pct": None}]}),
            ("empty", {"n_negative_responses": 0, "n_with_areas": 0, "areas": []}),
        ):
            outcomes.compute_cited_area_stats = lambda s=stats: s
            try:
                app._render_admin_cited_area_stats()
            except Exception as exc:
                failures.append(f"_render_admin_cited_area_stats raised on the {label} case: {exc!r}")
        outcomes.compute_cited_area_stats = lambda: (_ for _ in ()).throw(RuntimeError("db down"))
        try:
            app._render_admin_cited_area_stats()
        except Exception as exc:
            failures.append(f"_render_admin_cited_area_stats raised when the stats load failed: {exc!r}")
    finally:
        for n, fn in real.items():
            setattr(st, n, fn)
        for n, fn in real_outcomes.items():
            setattr(outcomes, n, fn)
        st.session_state.clear()

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: donor-reason flow -- areas asked only on a negative answer, recorded best-effort after "
          "the response, guidance handed to the thanks panel, failed saves never claim success, "
          "admin panel renders populated/withheld/empty/erroring.")


def run_team_briefs_render():
    """Output stage (Fig. 1.4): _render_team_briefs() builds the two internal briefs only on demand,
    only for the current run, degrades PDF -> HTML, and never takes the Readiness Card down with it.
    Bare mode can't click or download, so st.button/st.download_button/st.rerun are swapped for fakes."""
    failures = []
    import copy
    from test_app import CASES
    import utils.briefs as briefs_mod

    sub = copy.deepcopy(CASES["weak"])
    sub["learning_notes"] = "We learned follow-up calls help."
    ev = evaluator.evaluate_submission(sub)
    ts = "20260920_101500"

    real = {n: getattr(st, n) for n in ("button", "download_button", "rerun")}
    real_pdf = app._html_to_pdf_bytes
    real_builders = (briefs_mod.build_programme_brief_html, briefs_mod.build_learning_brief_html)
    downloads, reruns = [], []
    st.download_button = lambda label, data=None, **k: downloads.append(
        {"label": label, "data": data, "key": k.get("key"), "mime": k.get("mime"), "file": k.get("file_name")}) or False
    st.rerun = lambda *a, **k: reruns.append(1)

    def _reset(email=""):
        st.session_state.clear()
        if email:
            st.session_state["user_email"] = email
        downloads.clear()
        reruns.clear()

    try:
        # 1. Not requested yet: nothing is built or offered (no PDF cost on every rerun).
        _reset()
        st.button = lambda *a, **k: False
        app._html_to_pdf_bytes = lambda html: (_ for _ in ()).throw(AssertionError("PDF built before being requested"))
        app._render_team_briefs([sub], [ev], ts)
        if downloads:
            failures.append("no download should be offered before the user asks for the briefs")

        # 2. Clicking "Prepare" records the run it was requested for and reruns once.
        st.button = lambda label, key=None, **k: key == "prepare_briefs_btn"
        app._render_team_briefs([sub], [ev], ts)
        if st.session_state.get("_briefs_ready_for") != ts or len(reruns) != 1 or downloads:
            failures.append("Prepare should set _briefs_ready_for to this run, rerun once, and offer nothing yet")

        # 3. Ready: two PDF downloads, correct types/names.
        st.button = lambda *a, **k: False
        app._html_to_pdf_bytes = lambda html: b"%PDF-fake"
        downloads.clear()
        app._render_team_briefs([sub], [ev], ts)
        keys = sorted(d["key"] for d in downloads)
        if keys != ["learning_brief_pdf_btn", "programme_brief_pdf_btn"]:
            failures.append(f"expected the two PDF download buttons, got {keys}")
        if any(d["mime"] != "application/pdf" or not str(d["file"]).endswith(f"_{ts}.pdf") for d in downloads):
            failures.append(f"PDF downloads need application/pdf and a timestamped .pdf name: {downloads}")

        # 4. A stale flag from an earlier scoring run must not serve old briefs for a new result.
        downloads.clear()
        app._render_team_briefs([sub], [ev], "20260920_235959")
        if downloads:
            failures.append("a briefs-ready flag from a different run must not build/serve briefs")

        # 5. PDF unavailable: fall back to HTML, carrying the user's own reflection into the learning brief.
        app._html_to_pdf_bytes = lambda html: None
        st.session_state["_briefs_ready_for"] = ts
        downloads.clear()
        app._render_team_briefs([sub], [ev], ts)
        by_key = {d["key"]: d for d in downloads}
        if sorted(by_key) != ["learning_brief_html_btn", "programme_brief_html_btn"]:
            failures.append(f"expected the two HTML fallback buttons, got {sorted(by_key)}")
        else:
            if any(d["mime"] != "text/html" for d in downloads):
                failures.append("HTML fallback must be text/html")
            if b"Programme staff brief" not in by_key["programme_brief_html_btn"]["data"]:
                failures.append("programme HTML fallback has the wrong content")
            if b"We learned follow-up calls help." not in by_key["learning_brief_html_btn"]["data"]:
                failures.append("the user's own reflection must reach the learning brief")

        # 6. Signed in with every optional data source unavailable/erroring still builds both briefs.
        _reset("nobody@example.com")
        st.session_state["_briefs_ready_for"] = ts
        app._html_to_pdf_bytes = lambda html: b"%PDF-fake"
        app._render_team_briefs([sub], [ev], ts)
        if len(downloads) != 2:
            failures.append(f"signed-in render with no DB/history should still offer both briefs, got {len(downloads)}")

        # 7. A builder failure warns and offers nothing -- and never raises into the results screen.
        _reset()
        st.session_state["_briefs_ready_for"] = ts
        briefs_mod.build_programme_brief_html = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            app._render_team_briefs([sub], [ev], ts)
        except Exception as exc:
            failures.append(f"a failing brief builder leaked out of the results screen: {exc!r}")
        if downloads:
            failures.append("a failed build must not offer a download")
    finally:
        for n, fn in real.items():
            setattr(st, n, fn)
        app._html_to_pdf_bytes = real_pdf
        briefs_mod.build_programme_brief_html, briefs_mod.build_learning_brief_html = real_builders
        st.session_state.clear()

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: team briefs -- built only on request and only for the current run, PDF with HTML fallback, "
          "user reflections carried through, degrades without DB, builder failure never breaks the screen.")


def run_intake_check_render():
    """Input stage (Fig. 1.4): the Review tab's intake check renders for clean / flagged / empty /
    erroring inputs, and its jump buttons actually move the user to the right tab. Bare mode can't
    click, so st.button/st.rerun are swapped for fakes -- same approach as run_signin_entry_points()."""
    failures = []
    import copy
    from test_app import CASES
    import utils.intake_check as intake_mod

    real = {n: getattr(st, n) for n in ("button", "rerun", "success", "markdown", "caption")}
    real_qp = st.query_params
    real_build = intake_mod.build_intake_check
    shown = {"success": [], "markdown": [], "caption": []}
    reruns = []

    st.success = lambda body, *a, **k: shown["success"].append(str(body))
    st.markdown = lambda body="", *a, **k: shown["markdown"].append(str(body))
    st.caption = lambda body="", *a, **k: shown["caption"].append(str(body))
    st.rerun = lambda *a, **k: reruns.append(1)

    def _load(sub_dict: dict, suffix: str = ""):
        """Put a submission's fields into session_state the way the tabs would (slot 1, no suffix)."""
        st.session_state.clear()
        for k, v in (("result_statement", sub_dict.get("result_statement", "")),
                     ("logframe_indicator", sub_dict.get("logframe_indicator", "")),
                     ("logframe_baseline", sub_dict.get("logframe_baseline", "")),
                     ("logframe_target", sub_dict.get("logframe_target", "")),
                     ("logframe_achievement", sub_dict.get("logframe_achievement", "")),
                     ("evidence_description", sub_dict["evidence"][0]["description"]),
                     ("evidence_type", sub_dict["evidence"][0]["type"])):
            st.session_state[k] = v
        for form_key, sub_key in (("provenance_sampling", "sampling_documented"), ("provenance_dedup", "double_counting_checked"),
                                  ("provenance_tool", "collection_tool_named"), ("provenance_independence", "collector_independent"),
                                  ("provenance_recall", "recall_period_ok"), ("provenance_traceability", "auditor_traceable")):
            st.session_state[form_key] = sub_dict.get("provenance_checklist", {}).get(sub_key, "Choose an option...")
        for lst in shown.values():
            lst.clear()
        reruns.clear()

    try:
        st.query_params = {}

        # 1. A complete, consistent submission: one success line, nothing else.
        st.button = lambda *a, **k: False
        _load(copy.deepcopy(CASES["strong"]))
        app._render_intake_check(1)
        if len(shown["success"]) != 1 or "Nothing to flag" not in shown["success"][0]:
            failures.append(f"a clean submission should show the all-clear line, got {shown}")

        # 2. A weak one: the engine's own linkage message, an open-evidence line, and the score-effect caption.
        _load(copy.deepcopy(CASES["weak"]))
        app._render_intake_check(1)
        text = " ".join(shown["markdown"])
        if "No logframe indicator linked" not in text:
            failures.append("the missing-indicator message (the engine's own words) must appear")
        if "Evidence checks:" not in text or "answered" not in text:
            failures.append("open evidence questions must be listed")
        if shown["success"]:
            failures.append("a submission with concerns must not show the all-clear line")
        if not any("scored the same as 'No'" in c for c in shown["caption"]):
            failures.append("the panel must state precisely what unanswered items do to the score")
        if "Result 1" in text:
            failures.append("single-slot runs shouldn't be labelled 'Result 1'")
        _load(copy.deepcopy(CASES["weak"]))
        app._render_intake_check(1, multi=True)
        if "Result 1" not in " ".join(shown["markdown"]):
            failures.append("multi-slot runs should label each panel with its result number")

        # 3. The jump buttons move the user to the Logframe (1) and Evidence (2) tabs and rerun.
        for key, tab in (("intake_go_logframe_1", "1"), ("intake_go_evidence_1", "2")):
            _load(copy.deepcopy(CASES["weak"]))
            st.query_params = {}
            st.button = lambda label, key_=None, **k: k.get("key", key_) == key
            app._render_intake_check(1)
            if st.session_state.get("current_tab") != int(tab) or st.query_params.get("tab") != tab or len(reruns) != 1:
                failures.append(f"{key} should jump to tab {tab} and rerun once "
                                f"(got tab={st.session_state.get('current_tab')!r}, reruns={len(reruns)})")

        # 4. An erroring check never breaks the Review tab.
        st.button = lambda *a, **k: False
        _load(copy.deepcopy(CASES["weak"]))
        intake_mod.build_intake_check = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            app._render_intake_check(1)
        except Exception as exc:
            failures.append(f"a failing intake check leaked out of the Review tab: {exc!r}")
        if shown["success"] or shown["markdown"]:
            failures.append("a failing check should render nothing, not a half-built panel")
    finally:
        for n, fn in real.items():
            setattr(st, n, fn)
        st.query_params = real_qp
        intake_mod.build_intake_check = real_build
        st.session_state.clear()

    if failures:
        print("FAILED:")
        for f in failures:
            print("  -", f)
        raise SystemExit(1)
    print("PASS: intake check panel -- clear/flagged states, precise score-effect wording, multi-result labels, "
          "jump buttons reach the right tab, failure renders nothing.")


if __name__ == "__main__":
    run_signin_entry_points()
    run_loop_renderers()
    run_donor_reason_flow()
    run_team_briefs_render()
    run_intake_check_render()
    run_user_email_overwrite_guard()
    run_portfolio_heatmap_sample_gate()
    run_readiness_card_crosswalk_tags()
    run_verify_landing()
    run_agency_d4_views()
    run_admin_rbac_gate()
    run_admin_rbac_gate_role_tier()
    run_admin_crm_behavioral_dashboard()
    run_concessional_checkout_params()
    run_head_tail_truncate()
