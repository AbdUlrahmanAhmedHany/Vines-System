"""Email copies of notifications: what is emailed, to whom, how often, and the Brevo hand-off."""
import pytest

CONFIG = [("brevo_api_key", "xkeysib-test"), ("brevo_sender_email", "club@vines.test")]


def configure(w, extra=()):
    for name, value in [*CONFIG, *extra]:
        w.conn.execute(
            "insert into vault.decrypted_secrets values (%s,%s) on conflict (name) do update set decrypted_secret = excluded.decrypted_secret",
            (name, value),
        )


def notify(w, who, kind, title, body=""):
    return w.q1(
        "insert into public.notifications(member_id, kind, title, body) values (%s,%s,%s,%s) returning id",
        (w.members[who]["id"], kind, title, body),
    )


def run(w):
    return w.q1("select public.process_email_notifications()")


def outbox(w):
    return w.conn.execute("select to_email, subject, html, status, attempts, notification_ids from public.email_outbox order by created_at").fetchall()


def test_existing_notifications_are_never_emailed_when_the_feature_is_added(club):
    # The migration marks what already exists as handled; a fresh row afterwards is pending.
    assert club.q1("select count(*) from public.notifications where emailed_at is null") == 0
    nid = notify(club, "designer", "Task assigned", "x")
    assert club.q1("select emailed_at is null from public.notifications where id=%s", (nid,))


def test_one_digest_per_member_with_all_their_new_notifications(club):
    configure(club)
    notify(club, "designer", "Task assigned", "You were given a task: Poster")
    notify(club, "designer", "New comment", 'New comment on "Poster"', "Looks good")
    notify(club, "editor", "Request approved", "Your edit request was approved")
    assert run(club) == 2  # two digests handed to Brevo
    rows = outbox(club)
    assert sorted(r[0] for r in rows) == ["designer@vines.test", "editor@vines.test"]
    designer = next(r for r in rows if r[0] == "designer@vines.test")
    assert designer[1] == "Vines: 2 new task notifications"
    assert "You were given a task: Poster" in designer[2] and "Looks good" in designer[2]
    editor = next(r for r in rows if r[0] == "editor@vines.test")
    assert editor[1] == "Vines: Your edit request was approved"
    assert club.q1("select count(*) from public.notifications where emailed_at is null") == 0


def test_nothing_is_emailed_twice(club):
    configure(club)
    notify(club, "designer", "Task assigned", "once")
    run(club)
    run(club)
    run(club)
    assert len(outbox(club)) == 1
    assert club.q1("select count(*) from net.sent") == 1


def test_plain_status_changes_stay_in_the_app(club):
    configure(club)
    notify(club, "designer", "Status changed", 'Task "x" is now In Progress')
    assert run(club) == 0
    assert outbox(club) == []
    assert club.q1("select count(*) from public.notifications where emailed_at is null") == 0


@pytest.mark.parametrize(
    "kind",
    ["Task assigned", "Subtask assigned", "Task reassigned", "Subtask reassigned", "Edit request", "Reassignment request",
     "Request approved", "Request rejected", "Deadline approaching", "Task overdue", "Task updated", "Task blocked",
     "Subtask blocked", "Task completed", "Subtask completed", "New comment"],
)
def test_every_chosen_kind_is_emailed(club, kind):
    configure(club)
    notify(club, "designer", kind, "something happened")
    assert run(club) == 1


def test_a_member_who_switched_emails_off_gets_nothing(club):
    configure(club)
    assert club.try_sql("designer", "select public.set_email_notifications(false)")[0]
    notify(club, "designer", "Task assigned", "quiet please")
    assert run(club) == 0
    assert outbox(club) == []
    assert club.q1("select count(*) from public.notifications where emailed_at is null") == 0  # not queued up for later
    assert club.try_sql("designer", "select public.set_email_notifications(true)")[0]
    assert club.q1("select email_notifications from public.members where email='designer@vines.test'") is True


def test_inactive_members_and_old_notifications_are_skipped(club):
    configure(club)
    club.conn.execute("update public.members set status='Alumni' where email='outsider@vines.test'")
    notify(club, "outsider", "Task assigned", "to a member who left")
    old = notify(club, "designer", "Task assigned", "stale")
    club.conn.execute("update public.notifications set created_at = now() - interval '2 days' where id=%s", (old,))
    assert run(club) == 0
    assert outbox(club) == []


def test_text_from_members_is_escaped_in_the_email(club):
    configure(club)
    notify(club, "designer", "New comment", 'Comment on "<script>alert(1)</script>"', '<img src=x onerror=1> & more')
    run(club)
    html = outbox(club)[0][2]
    assert "<script>" not in html and "<img" not in html
    assert "&lt;script&gt;" in html and "&amp; more" in html


def test_post_to_brevo_has_the_key_sender_recipient_and_subject(club):
    configure(club, [("brevo_sender_name", "Vines Club"), ("app_url", "https://vines.example")])
    notify(club, "designer", "Task assigned", "Poster")
    run(club)
    url, body, headers = club.conn.execute("select url, body, headers from net.sent").fetchone()
    assert url == "https://api.brevo.com/v3/smtp/email"
    assert headers["api-key"] == "xkeysib-test"
    assert body["sender"] == {"name": "Vines Club", "email": "club@vines.test"}
    assert body["to"][0]["email"] == "designer@vines.test"
    assert body["subject"] == "Vines: Poster"
    assert "https://vines.example" in body["htmlContent"]


def test_without_a_key_nothing_is_sent_and_it_catches_up_once_configured(club):
    notify(club, "designer", "Task assigned", "early")
    assert run(club) == 0
    assert club.q1("select count(*) from net.sent") == 0
    assert [r[3] for r in outbox(club)] == ["Queued"]
    configure(club)
    assert run(club) == 1
    assert [r[3] for r in outbox(club)] == ["Sending"]


def answer(w, status, content="", error=None):
    rid = w.q1("select request_id from public.email_outbox where status='Sending'")
    w.conn.execute("insert into net._http_response values (%s,%s,%s,%s)", (rid, status, content, error))


def test_success_marks_sent_and_failures_retry_then_give_up(club):
    configure(club)
    notify(club, "designer", "Task assigned", "retry me")
    run(club)
    answer(club, 201)
    run(club)
    assert [r[3] for r in outbox(club)] == ["Sent"]

    club.conn.execute("delete from public.email_outbox")
    notify(club, "editor", "Task assigned", "flaky")
    run(club)  # attempt 1
    for expected_attempts in (1, 2):
        answer(club, 500, "boom")
        club.conn.execute("delete from net.sent")
        run(club)  # settles the failure, then retries
        status, attempts = club.conn.execute("select status, attempts from public.email_outbox").fetchone()
        assert (status, attempts) == ("Sending", expected_attempts + 1)
        club.conn.execute("delete from net._http_response")
    answer(club, 500, "still failing")
    run(club)
    status, attempts, err = club.conn.execute("select status, attempts, last_error from public.email_outbox").fetchone()
    assert (status, attempts) == ("Failed", 3)
    assert "500" in err and "still failing" in err


def test_members_cannot_read_or_run_any_of_it(club):
    configure(club)
    notify(club, "designer", "Task assigned", "secret?")
    run(club)
    for sql in (
        "select * from public.email_outbox",
        "select public.process_email_notifications()",
        "select email_private.vault_secret('brevo_api_key')",
        "select email_private.send_queued_emails()",
    ):
        ok, result = club.try_sql("designer", sql)
        assert not ok or result == [], (sql, result)
    for who in ("admin", "president"):
        assert not club.try_sql(who, "select email_private.vault_secret('brevo_api_key')")[0]


def test_the_digest_job_is_scheduled(club):
    assert club.q1("select count(*) from cron.job where jobname='email-notifications'") == 1
