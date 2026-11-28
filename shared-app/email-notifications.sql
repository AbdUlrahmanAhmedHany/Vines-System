-- Email copies of in-app notifications, sent through Brevo.
-- Run after task-subtasks-system.sql. Safe to run more than once.
--
-- Flow: every 5 minutes process_email_notifications() (1) turns each member's new, emailable
-- notifications into ONE digest row in email_outbox, then (2) posts queued digests to Brevo with
-- pg_net and checks the answers of earlier posts, retrying a failed one up to 3 times.
-- Settings live in Supabase Vault, so no key is ever stored in a table or in the app:
--   brevo_api_key       (required)  Brevo API key
--   brevo_sender_email  (required)  a sender address verified in Brevo
--   brevo_sender_name   (optional)  defaults to "Vines"
--   app_url             (optional)  site address, adds an "Open Vines" link to the email
-- Without the two required secrets nothing is sent and digests simply wait (they expire after 24 h).

create extension if not exists pg_net with schema extensions;

-- Functions that read the Vault live in their own schema that no app role can use, so the earlier
-- "grant execute on all functions in schema app_private" can never expose the Brevo key.
create schema if not exists email_private;
revoke all on schema email_private from public, anon, authenticated;

alter table public.members
  add column if not exists email_notifications boolean not null default true;

do $$
begin
  if not exists (select 1 from information_schema.columns
                 where table_schema = 'public' and table_name = 'notifications' and column_name = 'emailed_at') then
    alter table public.notifications add column emailed_at timestamptz;
    -- Notifications that exist now were never meant to be emailed.
    update public.notifications set emailed_at = now();
  end if;
end $$;
create index if not exists notifications_unemailed_idx on public.notifications(member_id) where emailed_at is null;

create table if not exists public.email_outbox (
  id uuid primary key default gen_random_uuid(),
  member_id uuid references public.members(id) on delete cascade,
  to_email text not null,
  to_name text not null default '',
  subject text not null,
  html text not null,
  notification_ids uuid[] not null default '{}',
  status text not null default 'Queued' check (status in ('Queued', 'Sending', 'Sent', 'Failed')),
  attempts integer not null default 0,
  request_id bigint,
  last_error text not null default '',
  created_at timestamptz not null default now(),
  sent_at timestamptz
);
create index if not exists email_outbox_status_idx on public.email_outbox(status, created_at);
alter table public.email_outbox enable row level security;
revoke all on public.email_outbox from anon, authenticated;

create or replace function app_private.html_escape(p_text text)
returns text language sql immutable set search_path = '' as $$
  select replace(replace(replace(replace(replace(coalesce(p_text, ''),
    '&', '&amp;'), '<', '&lt;'), '>', '&gt;'), '"', '&quot;'), '''', '&#39;')
$$;

-- Kinds worth an email: assignments, requests and their decisions, deadlines, blocked/completed, comments.
-- Plain status moves ("Status changed") stay in the app only.
create or replace function app_private.emailable_kind(p_kind text)
returns boolean language sql immutable set search_path = '' as $$
  select p_kind = any (array[
    'Task assigned', 'Subtask assigned', 'Task reassigned', 'Subtask reassigned',
    'Edit request', 'Reassignment request', 'Request approved', 'Request rejected',
    'Deadline approaching', 'Task overdue', 'Task updated',
    'Task blocked', 'Subtask blocked', 'Task completed', 'Subtask completed',
    'New comment'])
$$;

create or replace function email_private.vault_secret(p_name text)
returns text language sql stable security definer set search_path = '' as $$
  select decrypted_secret from vault.decrypted_secrets where name = p_name limit 1
$$;

-- Step 1: group each member's pending notifications into one digest.
create or replace function email_private.queue_notification_emails()
returns integer language plpgsql security definer set search_path = '' as $$
declare
  r record;
  v_url text := nullif(trim(coalesce(email_private.vault_secret('app_url'), '')), '');
  v_items text;
  v_subject text;
  v_html text;
  n integer := 0;
begin
  -- Nothing to send for these: wrong kind, member opted out / inactive / no address, or too old.
  update public.notifications nt set emailed_at = now()
  where nt.emailed_at is null and (
    not app_private.emailable_kind(nt.kind)
    or nt.created_at < now() - interval '24 hours'
    or not exists (select 1 from public.members m
                   where m.id = nt.member_id and m.status = 'Active' and m.email_notifications
                     and position('@' in coalesce(m.email, '')) > 1));

  for r in
    select m.id as member_id, m.email, m.name,
           array_agg(nt.id order by nt.created_at) as ids,
           array_agg(nt.kind order by nt.created_at) as kinds,
           array_agg(nt.title order by nt.created_at) as titles,
           array_agg(nt.body order by nt.created_at) as bodies
    from public.notifications nt join public.members m on m.id = nt.member_id
    where nt.emailed_at is null
    group by m.id, m.email, m.name
  loop
    select string_agg(
      '<li style="margin:0 0 12px"><strong>' || app_private.html_escape(k) || '</strong><br>'
      || app_private.html_escape(t)
      || case when coalesce(b, '') <> '' then '<br><span style="color:#555">' || app_private.html_escape(b) || '</span>' else '' end
      || '</li>', '' order by ord)
    into v_items
    from unnest(r.kinds, r.titles, r.bodies) with ordinality as x(k, t, b, ord);

    v_subject := case when cardinality(r.ids) = 1 then 'Vines: ' || left(r.titles[1], 120)
                      else 'Vines: ' || cardinality(r.ids) || ' new task notifications' end;
    v_html := '<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;color:#111;max-width:560px">'
      || '<p>Hi ' || app_private.html_escape(split_part(coalesce(r.name, ''), ' ', 1)) || ',</p>'
      || '<ul style="padding-left:18px">' || v_items || '</ul>'
      || case when v_url is not null
           then '<p><a href="' || app_private.html_escape(v_url) || '" style="color:#0a58ca">Open Vines</a></p>' else '' end
      || '<p style="color:#777;font-size:12px">You get these because you are a Vines member. '
      || 'Switch them off any time with &ldquo;Email me&rdquo; in the bell panel on the site.</p></div>';

    insert into public.email_outbox(member_id, to_email, to_name, subject, html, notification_ids)
    values (r.member_id, r.email, coalesce(r.name, ''), v_subject, v_html, r.ids);
    update public.notifications set emailed_at = now() where id = any (r.ids);
    n := n + 1;
  end loop;
  return n;
end
$$;

-- Step 2: hand queued digests to Brevo and settle the ones sent earlier.
create or replace function email_private.send_queued_emails()
returns integer language plpgsql security definer set search_path = '' as $$
declare
  v_key text := nullif(trim(coalesce(email_private.vault_secret('brevo_api_key'), '')), '');
  v_sender text := nullif(trim(coalesce(email_private.vault_secret('brevo_sender_email'), '')), '');
  v_sender_name text := coalesce(nullif(trim(coalesce(email_private.vault_secret('brevo_sender_name'), '')), ''), 'Vines');
  e record;
  v_id bigint;
  n integer := 0;
begin
  -- Settle digests that were posted earlier.
  update public.email_outbox o set
    status = case when r.status_code between 200 and 299 then 'Sent'
                  when o.attempts >= 3 then 'Failed' else 'Queued' end,
    sent_at = case when r.status_code between 200 and 299 then now() end,
    last_error = case when r.status_code between 200 and 299 then ''
                      else left(coalesce(r.error_msg, 'Brevo answered ' || coalesce(r.status_code::text, '?') || ' ' || coalesce(r.content, '')), 300) end,
    request_id = null
  from net._http_response r
  where o.status = 'Sending' and o.request_id = r.id;
  -- A post that never got an answer is tried again like a failed one.
  update public.email_outbox set
    status = case when attempts >= 3 then 'Failed' else 'Queued' end,
    last_error = 'No answer from Brevo', request_id = null
  where status = 'Sending' and created_at < now() - interval '30 minutes';
  update public.email_outbox set status = 'Failed', last_error = 'Not sent within 24 hours'
  where status = 'Queued' and created_at < now() - interval '24 hours';
  delete from public.email_outbox where status in ('Sent', 'Failed') and created_at < now() - interval '30 days';

  if v_key is null or v_sender is null then
    return 0;
  end if;

  for e in
    select * from public.email_outbox where status = 'Queued' and attempts < 3 order by created_at limit 50
  loop
    v_id := net.http_post(
      url := 'https://api.brevo.com/v3/smtp/email',
      body := jsonb_build_object(
        'sender', jsonb_build_object('name', v_sender_name, 'email', v_sender),
        'to', jsonb_build_array(jsonb_build_object('email', e.to_email, 'name', e.to_name)),
        'subject', e.subject,
        'htmlContent', e.html),
      headers := jsonb_build_object('api-key', v_key, 'content-type', 'application/json', 'accept', 'application/json'));
    update public.email_outbox set status = 'Sending', attempts = attempts + 1, request_id = v_id where id = e.id;
    n := n + 1;
  end loop;
  return n;
end
$$;

create or replace function public.process_email_notifications()
returns integer language plpgsql security definer set search_path = '' as $$
begin
  perform email_private.queue_notification_emails();
  return email_private.send_queued_emails();
end
$$;
revoke all on function public.process_email_notifications() from public, anon, authenticated;
revoke all on function email_private.queue_notification_emails(), email_private.send_queued_emails(),
  email_private.vault_secret(text) from public, anon, authenticated;

-- Each person's own switch.
create or replace function public.set_email_notifications(p_on boolean)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if app_private.current_member_id() is null then raise exception 'Sign in first.'; end if;
  update public.members set email_notifications = coalesce(p_on, true) where id = app_private.current_member_id();
end
$$;
revoke all on function public.set_email_notifications(boolean) from public, anon, authenticated;
grant execute on function public.set_email_notifications(boolean) to authenticated;

create extension if not exists pg_cron;
select cron.unschedule(jobid) from cron.job where jobname = 'email-notifications';
select cron.schedule('email-notifications', '*/5 * * * *', 'select public.process_email_notifications()');
