-- 0059_outcome_cited_areas.sql
-- Donor-reason capture (Laudon & Laudon 2020, Fig. 1.4 Feedback stage): when a user
-- reports that a donor asked for revisions or rejected a report, we ask which areas the
-- donor raised, so ImpactProof's own checks can be compared against real donor feedback.
--
-- A SEPARATE table, not a column on outcome_feedback (0016): a new column on the live
-- table would break every existing outcome_feedback query if this migration weren't
-- applied yet, whereas a missing table here only loses this one feature -- the app's
-- inserts into it are best-effort and swallow errors.
--
-- Same privacy model as outcome_feedback: user_hash is a one-way sha256 hash
-- (metrics.session_hash()), never the email, so a row can't be joined back to an
-- account. Enum values ONLY -- the CHECK constraint below makes "no free text can land
-- here" a database-level guarantee, not just an application convention. The 8 criterion
-- names must stay in sync with evaluator.DIMENSION_MAP (test_outcomes.py asserts this).
--
-- Depends on nothing (ref_id is a soft reference to outcome_feedback.ref_id, like
-- assessment_links -> assessment_facts). APPLIED TO PRODUCTION 2026-09-20 via the Supabase
-- SQL editor; verified: RLS on, 1 policy, app_audits_rw has select/insert and no delete.

create table if not exists outcome_cited_areas (
  id          bigserial primary key,
  ref_id      text not null,
  user_hash   text not null,
  area        text not null check (area in (
                'Directness', 'Verification', 'Recency', 'Definition',
                'Measurement', 'Integrity', 'Scope', 'Governance', 'Other'
              )),
  created_at  timestamptz not null default now(),
  unique (ref_id, user_hash, area)
);

create index if not exists outcome_cited_areas_area_idx on outcome_cited_areas(area);

-- RLS (Laudon Ch.8 hardening convention): only app_audits_rw (utils/outcomes.py's own
-- connection) ever touches this table; default-deny for every other role. No update/delete
-- grant -- append-only, and there is no plaintext email to purge on an "erase my history"
-- request (same reasoning as outcome_feedback).
alter table outcome_cited_areas enable row level security;
create policy outcome_cited_areas_service_bypass on outcome_cited_areas
  for all to app_audits_rw using (true) with check (true);
grant select, insert on outcome_cited_areas to app_audits_rw;
grant usage, select on outcome_cited_areas_id_seq to app_audits_rw;

-- ============================================================
-- DOWN (manual rollback -- this repo has no down-migration tooling; run by
-- hand in the SQL editor if this migration needs to be reverted)
-- ============================================================
-- drop table if exists outcome_cited_areas;
