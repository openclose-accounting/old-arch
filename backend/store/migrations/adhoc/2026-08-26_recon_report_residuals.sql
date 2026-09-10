-- 2026-08-26 — `recon_data_report.recons[].residuals`: the signed {day, diff}
-- objects beside the `residual_days` the view already carried.
--
-- Days alone cannot answer a cross-family question. Two families off by
-- +1736.00 and -1736.00 on 2026-02-05 is a swap; the same two days off by
-- amounts that do not net is not, and with days only the directory reads
-- identically either way. Everything that needed to net therefore had to call
-- `get_recon` once per recon to re-assemble what this one view already had.
--
-- Additive: `residual_days` keeps its name, its shape and its position, so
-- `read_model.get_workspace` and the recon cards that render it are untouched.
--
-- NOT auto-applied. `provision_organization.py` globs `migrations/organization/*.sql`
-- only, and the regenerated `001_init.sql` already carries this shape — so a NEW
-- organization gets it for free. This is the catch-up for a database provisioned
-- before the change:
--
--     python3 backend/store/migrations/adhoc/apply.py --organization <org> \
--       --file backend/store/migrations/adhoc/2026-08-26_recon_report_residuals.sql
--
-- Idempotent — `create or replace` keeps the two output columns (`case_id`,
-- `recons`) it already had, which is what makes replacing it legal at all.

begin;

create or replace view recon_data_report as
select
  rd.case_id,
  jsonb_agg(
    jsonb_build_object(
      'id',             rd.id,
      'about',          rd.about,
      'recon_type',     rd.recon_type,
      'attempts',       (select count(*) from recon_data_results r
                          where r.case_id = rd.case_id and r.recon_id = rd.id),
      'latest_verdict', latest.verdict,
      'matched',        latest.matched,
      'residual_days',  coalesce(latest.residual_days, '[]'::jsonb),
      'residuals',      coalesce(latest.residuals, '[]'::jsonb)
    )
    order by rd.id
  ) as recons
from recon_data rd
-- LEFT JOIN: a recon with no results yet still belongs in the directory.
left join lateral (
  select r.verdict, r.matched, r.residuals,
         (select jsonb_agg(d.value -> 'day')
            from jsonb_array_elements(coalesce(r.residuals, '[]'::jsonb)) d) as residual_days
    from recon_data_results r
   where r.case_id = rd.case_id and r.recon_id = rd.id
   order by r.attempt desc
   limit 1
) latest on true
group by rd.case_id;

commit;
