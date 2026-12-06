\set ON_ERROR_STOP on
\if :{?confirm}
\else
\set confirm 0
\endif

begin;

create temp table lt_users on commit drop as
  select id from auth.users
  where username ~ '^loadtest-[0-9]{3}$' and email like '%@loadtest.local';

create temp table lt_alphas on commit drop as
  select id from research.alpha where user_id in (select id from lt_users);

create temp table lt_runs on commit drop as
  select id from research.alpha_runs where alpha_id in (select id from lt_alphas);

select 'auth.users (cleanup.sh xoá sau)' as bang, count(*) as so_dong from lt_users
union all select 'research.alpha', count(*) from lt_alphas
union all select 'research.alpha_runs', count(*) from lt_runs
union all select 'research.alpha_submission', count(*) from research.alpha_submission
  where alpha_id in (select id from lt_alphas)
union all select 'research.alpha_tag', count(*) from research.alpha_tag
  where alpha_id in (select id from lt_alphas)
union all select 'research.self_correlation_check', count(*) from research.self_correlation_check
  where run_id in (select id from lt_runs)
union all select 'research.run_result', count(*) from research.run_result
  where run_id in (select id from lt_runs)
union all select 'research.alpha_health', count(*) from research.alpha_health
  where run_id in (select id from lt_runs);

select status, count(*) as so_run from research.alpha_runs
  where id in (select id from lt_runs) group by status order by status;

do $guard$
declare
  n_member bigint;
  n_mega bigint;
  n_corr bigint;
begin
  select count(*) into n_member from pool.member where alpha_id in (select id from lt_alphas);
  select count(*) into n_mega from pool.mega_alpha_input
    where alpha_id in (select id from lt_alphas) or os_run_id in (select id from lt_runs);
  select count(*) into n_corr from research.self_correlation_check
    where against_alpha_id in (select id from lt_alphas)
      and (run_id is null or run_id not in (select id from lt_runs));
  if n_member > 0 or n_mega > 0 or n_corr > 0 then
    raise exception 'cleanup_alphas: dừng, không xoá gì. pool.member=% pool.mega_alpha_input=% self_correlation_check của run khác trỏ alpha test=%',
      n_member, n_mega, n_corr;
  end if;
end
$guard$;

delete from research.alpha_submission where alpha_id in (select id from lt_alphas);
delete from research.self_correlation_check where run_id in (select id from lt_runs);
delete from research.run_result where run_id in (select id from lt_runs);
delete from research.alpha_health where run_id in (select id from lt_runs);
delete from research.alpha_runs where id in (select id from lt_runs);
delete from research.alpha_tag where alpha_id in (select id from lt_alphas);
delete from research.alpha where id in (select id from lt_alphas);

\if :confirm
commit;
\echo 'cleanup_alphas: ĐÃ XOÁ (confirm=1)'
\else
rollback;
\echo 'cleanup_alphas: chạy khô, đã rollback, không xoá gì (thêm --confirm để xoá)'
\endif
