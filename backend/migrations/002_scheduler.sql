-- Autonomous scheduler: Supabase pg_cron + pg_net call the backend tick every minute.
-- 1) Dashboard -> Database -> Extensions: enable pg_cron and pg_net (or run the two lines below).
-- 2) Replace the two placeholders, run this file in the SQL editor.
--    The secret is stored in Supabase Vault, not in the cron job text.
create extension if not exists pg_cron;
create extension if not exists pg_net;

select vault.create_secret('REPLACE_WITH_CRON_SECRET', 'anchorline_cron_secret');

select cron.schedule(
  'anchorline-tick',
  '* * * * *',
  $$
  select net.http_post(
    url := 'https://REPLACE_WITH_RENDER_APP.onrender.com/internal/tick?trigger=pg_cron',
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'X-Cron-Secret', (select decrypted_secret from vault.decrypted_secrets where name = 'anchorline_cron_secret')
    ),
    body := '{}'::jsonb,
    timeout_milliseconds := 30000
  );
  -- also touches the database every minute so the free project never idles into a pause
  insert into operating_costs(day, service, metric, quantity, estimated_cost_usd, actual_charge_usd, updated_at)
  values (current_date, 'supabase', 'pg_cron_runs', 1, 0, 0, now())
  on conflict (day, service, metric) do update set quantity = operating_costs.quantity + 1, updated_at = now();
  $$
);

-- inspect: select * from cron.job_run_details order by start_time desc limit 20;
-- stop:    select cron.unschedule('anchorline-tick');
