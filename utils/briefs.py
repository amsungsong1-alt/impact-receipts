"""
utils/briefs.py — Laudon & Laudon (2020) Fig. 1.4, Output stage: "output must reach the right
decision-maker in the right form." One scored result serves three audiences; ImpactProof's
Readiness Card already answers the donor's question ("are targets being met?"). This module
adds the other two internal views, both built from the SAME scored result -- nothing new is
estimated, scored, or generated:

  * build_programme_brief_html()  -- programme staff: "what needs correcting this week?"
  * build_learning_brief_html()   -- internal learning: "what would we do differently?"

Pure string assembly, no Streamlit, no DB, no API call (same contract as utils/receipts.py --
the caller supplies already-fetched data; app.py's _html_to_pdf_bytes() converts to PDF and the
download degrades to HTML if xhtml2pdf isn't installed). Self-contained HTML, no external assets,
and deliberately plain markup/ASCII glyphs so xhtml2pdf renders it faithfully.

Unlike receipts.py, these briefs embed USER-AUTHORED text (result statements, reflections), so
every interpolated value goes through html.escape() -- never trust a string into markup.

Not built, on purpose: a beneficiary "community summary" (the app holds no data about
beneficiaries' situations, so any such text would be invented) and a donor-specific accountability
report (that is the existing Readiness Card). These briefs are internal working documents: they are
not registered for ?verify= and never schedule a donor-outcome follow-up.
"""
from __future__ import annotations
from html import escape

DISCLAIMER = (
    "Built only from what you entered and ImpactProof's deterministic checks -- the same inputs "
    "always give the same brief. Nothing here is estimated or generated, and every input is "
    "self-declared: this is a working document, not verified evidence or independent assurance."
)

_CSS = """
@page { size: a4; margin: 1.5cm; }
body { font-family: Arial, sans-serif; color: #222; font-size: 11px; }
h1 { font-size: 19px; margin: 0; color: #1B5E20; }
h2 { font-size: 14px; margin: 8px 0 0 0; color: #1B5E20; border-bottom: 1px solid #C8E6C9; }
h3 { font-size: 12px; margin: 6px 0 0 0; }
p { margin: 0; }
ol, ul { margin: 0; }
li { margin: 0; }
.muted { color: #666; font-size: 10px; }
.box { border: 1px solid #ccc; padding: 4px 7px; margin: 4px 0; }
.warn { border: 1px solid #F0C36D; background-color: #FFF8E1; padding: 4px 7px; margin: 4px 0; }
.quote { border: 1px solid #ddd; background-color: #FAFAFA; padding: 4px 7px; margin: 2px 0; }
.foot { color: #666; font-size: 9px; margin-top: 10px; border-top: 1px solid #ddd; }
table.scores { border-collapse: collapse; }
table.scores td, table.scores th { border-bottom: 1px solid #ddd; padding: 2px 10px 2px 0; text-align: left; }
"""


def _e(value) -> str:
    return escape("" if value is None else str(value), quote=True)


def _para(text) -> str:
    """Escaped text with newlines preserved as line breaks."""
    return _e(text).replace("\r\n", "\n").replace("\n", "<br/>")


def _snippet(submission: dict, limit: int = 160) -> str:
    text = " ".join(str(submission.get("result_statement") or "").split())
    if not text:
        return "(no result statement entered)"
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _page(title: str, subtitle: str, generated_on: str, body: str) -> str:
    when = f"Generated {_e(generated_on)}" if generated_on else ""
    return (
        f'<!doctype html><html><head><meta charset="utf-8"><title>{_e(title)}</title>'
        f"<style>{_CSS}</style></head><body>"
        f"<h1>{_e(title)}</h1><p class=\"muted\">{_e(subtitle)}"
        f"{' &middot; ' if when else ''}{when}</p>"
        f"{body}"
        f'<p class="foot">{_e(DISCLAIMER)}</p></body></html>'
    )


def _score_table(ev: dict) -> str:
    threshold = ev.get("threshold_used")
    conf, clar = ev.get("confidence_score"), ev.get("clarity_score")

    def _row(name, score):
        if score is None:
            return ""
        status = ""
        if threshold is not None:
            status = "meets your threshold" if score >= threshold else "below your threshold"
        return f"<tr><th>{name}</th><td>{_e(score)} / 5.0</td><td>{_e(status)}</td></tr>"

    rows = _row("Confidence", conf) + _row("Clarity", clar)
    if not rows:
        return ""
    note = ""
    if threshold is not None:
        track = f" ({_e(ev.get('track_label'))})" if ev.get("track_label") else ""
        note = f'<p class="muted">Threshold for your organisation type: {_e(threshold)}{track}</p>'
    return f'<table class="scores">{rows}</table>{note}'


def ranked_fixes(ev: dict, limit: int | None = None) -> list:
    """The result's fixes, biggest score impact first (stable for ties, so equal-impact fixes keep
    the engine's own order). Fixes without a numeric impact sort last."""
    fixes = list(ev.get("fixes") or [])
    fixes.sort(key=lambda f: -(f.get("score_impact_value") or 0))
    return fixes[:limit] if limit else fixes


def build_programme_brief_html(submissions: list, evaluations: list, generated_on: str = "",
                               max_fixes: int = 5) -> str:
    """Programme staff view: what needs correcting this week. One section per scored result:
    status against the organisation's own threshold, the top fixes ranked by score impact (each
    with a blank owner/done line for the team to fill in), the weakest link, what would move the
    score most, and anything to double-check before sending."""
    sections = []
    for i, (sub, ev) in enumerate(zip(submissions or [], evaluations or []), start=1):
        sub, ev = sub or {}, ev or {}
        part = [f"<h2>Result {i}: {_e(_snippet(sub))}</h2>"]
        if ev.get("verdict"):
            part.append(f"<p><b>Status:</b> {_e(ev['verdict'])}</p>")
        part.append(_score_table(ev))

        fixes = ranked_fixes(ev, max_fixes)
        part.append("<h3>Fix this week</h3>")
        if fixes:
            items = []
            for f in fixes:
                where = f" <span class=\"muted\">(edit: {_e(f['field_label'])})</span>" if f.get("field_label") else ""
                impact = f" <span class=\"muted\">[{_e(f['score_impact'])}]</span>" if f.get("score_impact") else ""
                items.append(
                    f"<li>{_e(f.get('message', ''))}{where}{impact}"
                    f'<br/><span class="muted">[ ] Done &nbsp;&nbsp; Owner: ______________ &nbsp;&nbsp; By: __________</span></li>'
                )
            part.append("<ol>" + "".join(items) + "</ol>")
            total = len(ev.get("fixes") or [])
            if total > len(fixes):
                part.append(f'<p class="muted">Showing the {len(fixes)} highest-impact of {total} fixes.</p>')
        else:
            part.append("<p>No fixes were triggered for this result.</p>")

        weakest = ev.get("weakest_link") or {}
        if weakest.get("weakest_dimension"):
            pct = weakest.get("weakest_pct")
            pct_txt = f" ({pct:.0f}% of target)" if isinstance(pct, (int, float)) else ""
            # gap_rationale is deliberately NOT shown: it describes the Confidence/Clarity balance
            # ("evenly matched..."), not why this criterion is weakest, and reads as a contradiction
            # on a page whose job is "what to fix".
            part.append(f'<div class="box"><b>Weakest link: {_e(weakest["weakest_dimension"])}</b>{pct_txt}</div>')

        movers = [r for r in (ev.get("criterion_sensitivity") or []) if (r.get("delta") or 0) > 0][:3]
        if movers:
            part.append("<h3>What would move the score most</h3><ul>" + "".join(
                f"<li>{_e(r['dimension'])}: +{_e(r['delta'])} on {_e(r.get('axis', ''))} if improved one step</li>"
                for r in movers) + "</ul>")

        checks = [f.get("issue") for f in (ev.get("data_quality_flags") or []) if f.get("issue")]
        checks += list(ev.get("content_issues") or [])
        if checks:
            part.append('<div class="warn"><b>Double-check before this goes anywhere</b><ul>' + "".join(
                f"<li>{_e(c)}</li>" for c in checks) + "</ul></div>")
        sections.append("".join(part))

    if not sections:
        sections.append("<p>No scored results to summarise.</p>")
    return _page("Programme staff brief", "What needs correcting this week", generated_on, "".join(sections))


def build_learning_brief_html(submissions: list, evaluations: list, generated_on: str = "", *,
                              revision: dict | None = None, streak_dimension: str | None = None,
                              monthly_trend: dict | None = None, indicator_findings: list | None = None,
                              interrogator: list | None = None) -> str:
    """Internal learning view: what would we do differently? Every section appears only when there
    is real data behind it; nothing is padded. Inputs (all optional, all already computed by the app):

      revision           {"delta": assessment_links.get_delta(), "changes": assessment_facts.get_rule_changes()}
      streak_dimension   assessment_links.detect_systemic_gap_streak()
      monthly_trend      evaluator.summarize_monthly_trend()
      indicator_findings indicator_stewardship.find_indicator_inconsistencies()
      interrogator       one list per result of utils.interrogator.select_questions() items
    """
    parts = []

    # 1. What changed since the last attempt (Feedback stage).
    delta = (revision or {}).get("delta") or {}
    changes = (revision or {}).get("changes")
    if delta:
        lines = []
        for axis, key in (("Confidence", "confidence"), ("Clarity", "clarity")):
            before, after = delta.get(f"parent_{key}_score"), delta.get(f"{key}_score")
            d = delta.get(f"delta_{key}")
            if before is not None and after is not None:
                sign = f"{d:+}" if isinstance(d, (int, float)) else ""
                lines.append(f"<li>{axis}: {_e(before)} to {_e(after)} ({_e(sign)})</li>")
        p_dim, n_dim = delta.get("parent_weakest_dimension"), delta.get("weakest_dimension")
        if p_dim and n_dim:
            lines.append(f"<li>Weakest link: {_e(p_dim)} to {_e(n_dim)}"
                         f"{' (unchanged)' if p_dim == n_dim else ''}</li>")
        block = ["<h2>What changed since your last attempt</h2><ul>" + "".join(lines) + "</ul>"]
        if changes:
            for label, key in (("Resolved", "cleared"), ("Still open", "still_firing"), ("New issue", "newly_fired")):
                for entry in changes.get(key) or []:
                    text = entry.get("rationale") or entry.get("rule_id") or ""
                    block.append(f"<p><b>{label} - {_e(entry.get('criterion'))}.</b> {_e(text)}</p>")
            if changes.get("rule_base_changed"):
                block.append('<p class="muted">The rule base was updated between these two runs, so a rule '
                             "shown as resolved may reflect that change rather than your edit.</p>")
            block.append('<p class="muted">Compares which rules fired on each run. Your text itself is not '
                         "stored, so field-by-field edits cannot be shown.</p>")
        parts.append("".join(block))

    # 2. Repeated gap and this month's pattern (operational intelligence).
    if streak_dimension:
        parts.append(
            f'<h2>A gap that keeps coming back</h2><div class="warn"><b>{_e(streak_dimension)}</b> has been '
            "your weakest link across your last 3 checks. That points at a process gap, not a one-off "
            "-- worth fixing at the process level, not just in this one result.</div>")
    top_gap = (monthly_trend or {}).get("top_gap")
    if monthly_trend and top_gap:
        parts.append(
            f"<h2>This month's pattern</h2><p>Across {_e(monthly_trend.get('n_results'))} saved result(s) in "
            f"{_e(monthly_trend.get('month'))}, <b>{_e(top_gap.get('dimension'))}</b> failed most often "
            f"({_e(top_gap.get('fail_pct'))}%).</p><p>{_e(top_gap.get('tip'))}</p>")

    # 3. Indicators tracked inconsistently.
    if indicator_findings:
        items = []
        for f in indicator_findings:
            detail = []
            if len(f.get("distinct_targets") or []) > 1:
                detail.append("targets recorded: " + ", ".join(_e(t) for t in f["distinct_targets"]))
            if len(f.get("distinct_baselines") or []) > 1:
                detail.append("baselines recorded: " + ", ".join(_e(b) for b in f["distinct_baselines"]))
            items.append(f"<li><b>{_e(f.get('indicator_name'))}</b> - used {_e(f.get('use_count'))} times; "
                         f"{'; '.join(detail)}</li>")
        parts.append("<h2>Indicators reported inconsistently</h2><p>Indicator names your team has used more "
                     "than once with a different target or baseline -- a sign a definition may have drifted, "
                     "or two different things are tracked under one name.</p><ul>" + "".join(items) + "</ul>")

    # 4. Per result: the user's own reflections, and questions worth putting to the team.
    for i, (sub, ev) in enumerate(zip(submissions or [], evaluations or []), start=1):
        sub, ev = sub or {}, ev or {}
        block = [f"<h2>Result {i}: {_e(_snippet(sub))}</h2>"]
        weakest = (ev.get("weakest_link") or {}).get("weakest_dimension")
        if weakest:
            block.append(f"<p><b>Weakest link:</b> {_e(weakest)}</p>")

        notes = [("What you learned and how the programme adapted", sub.get("learning_notes")),
                 ("Limitations you noted", sub.get("limitations_notes"))]
        written = [(label, text) for label, text in notes if str(text or "").strip()]
        if written:
            block.append('<h3>In your own words</h3><p class="muted">Written by you, reproduced as entered.</p>')
            for label, text in written:
                block.append(f'<p><b>{_e(label)}</b></p><div class="quote">{_para(text)}</div>')
        else:
            block.append('<div class="box"><b>Nothing written yet.</b> The prompt on the results screen is: '
                         '"What did you learn from this result, and how did your program adapt?" '
                         "Writing even two sentences is what turns a score into learning.</div>")

        questions = [q for q in ((interrogator[i - 1] if interrogator and i - 1 < len(interrogator) else None) or [])
                     if not q.get("declined") and q.get("question")]
        if questions:
            block.append("<h3>Questions to put to your team</h3><p class=\"muted\">Pre-authored donor-style "
                         "questions matched to checks that fired on this result -- not generated.</p><ol>"
                         + "".join(f"<li>{_e(q['question'])} <span class=\"muted\">({_e(q.get('criterion'))})</span></li>"
                                   for q in questions) + "</ol>")
        parts.append("".join(block))

    if not parts:
        parts.append("<p>No scored results to summarise.</p>")
    return _page("Internal learning brief", "What would we do differently?", generated_on, "".join(parts))
