"""Student password and local classroom contracts against the real C service."""

import sqlite3

import pytest

from test_campus_architecture import Campus, post, success

pytestmark = pytest.mark.asyncio
EMAIL = "test.alice@student.must.edu.mo"
PASSWORD = "Campus-alice-2026"
SECOND = "Another passphrase 123"


async def login(client, password=PASSWORD, email=EMAIL):
    return await post(client, "/auth/password", {"email": email, "password": password})


async def test_campus_rejects_demo_emails_legacy_binding_and_unverified_logins(
    tmp_path,
):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.client()
        assert not success(await c.get("/api/health")).get("test_mode")
        for address, purpose in [
            ("test.stuA@student.must.edu.mo", "register"),
            (EMAIL, "bind"),
            ("any@must.edu.mo", "register"),
        ]:
            result = await post(
                c,
                "/auth/challenges",
                {"email": address, "purpose": purpose, "username": "alice"},
            )
            assert result.status_code == 422
        assert not env.mail
        assert (await login(c)).status_code == 401
        assert (
            await login(c, email="test.stua@student.must.edu.mo")
        ).status_code == 422
        assert (
            await post(c, "/login", {"username": "alice", "password": PASSWORD})
        ).status_code == 403


async def test_password_requires_email_proof_and_survives_restart(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.client()
        reply = success(
            await post(
                c,
                "/auth/challenges",
                {"purpose": "register", "email": EMAIL, "username": "alice"},
            )
        )
        assert set(reply) == {"challenge_id"}
        fields = dict(reply, purpose="register", code=env.mail.pop((EMAIL, "register")))
        for path in ("/auth/verify", "/auth/cli-ticket"):
            assert (await post(c, path, fields)).status_code == 422
            weak = await post(c, path, dict(fields, password="Short1"))
            assert weak.status_code == 422 and "Short1" not in weak.text
        bad = dict(
            fields,
            code=str((int(fields["code"]) + 1) % 1000000).zfill(6),
            password=PASSWORD,
        )
        assert (await post(c, "/auth/verify", bad)).status_code == 401
        assert (await login(c)).status_code == 401
        me = success(await post(c, "/auth/verify", dict(fields, password=PASSWORD)))
        success(await post(c, "/logout"))
    async with env.run():
        c = await env.client()
        assert (await login(c, SECOND)).status_code == 401
        assert success(await login(c, email=EMAIL.upper())) == me
        assert success(await c.get("/api/auth/password")) == {"has_password": True}
        assert not env.mail
        with sqlite3.connect(env.database) as db:
            assert PASSWORD not in "".join(db.iterdump())


async def test_reset_uses_its_own_code_revokes_sessions_tickets_and_old_password(
    tmp_path,
):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.sign_in("alice")
        other = await env.client()
        env.offset += 61
        code = await env.challenge(other, "alice", "login")
        assert (
            await post(other, "/auth/reset", dict(code, password=SECOND))
        ).status_code == 422
        success(await post(other, "/auth/cli-ticket", code))
        env.offset += 61
        reset = await env.challenge(other, "alice", "reset")
        assert (await post(other, "/auth/verify", reset)).status_code == 422
        request = dict(reset, password=SECOND)
        success(await post(other, "/auth/reset", request))
        assert (await post(other, "/auth/reset", request)).status_code == 401
        assert (await c.get("/api/me")).status_code == 401
        with sqlite3.connect(env.database) as db:
            assert db.execute("SELECT count(*) FROM ticket").fetchone() == (0,)
        assert (await login(other, PASSWORD)).status_code == 401
        assert success(await login(other, SECOND))["username"] == "alice"


async def test_personal_change_and_first_password_for_otp_only_student(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.sign_in("alice")
        other = await env.client()
        assert (
            await post(other, "/auth/change-password", {"password": SECOND})
        ).status_code == 401
        invalid = await post(
            c, "/auth/change-password", {"password": SECOND, "current_password": SECOND}
        )
        assert invalid.status_code in (400, 403)
        success(
            await post(
                c,
                "/auth/change-password",
                {"password": SECOND, "current_password": PASSWORD},
            )
        )
        success(await post(c, "/logout"))
        assert (await login(c)).status_code == 401
        success(await login(c, SECOND))
        success(await post(c, "/logout"))
        with sqlite3.connect(env.database) as db:
            db.execute("DELETE FROM student_password")
        env.offset += 61
        old = await env.sign_in("alice", "login")
        assert success(await old.get("/api/auth/password")) == {"has_password": False}
        success(await post(old, "/auth/change-password", {"password": SECOND}))
        assert (
            await post(old, "/auth/change-password", {"password": PASSWORD})
        ).status_code == 403
        success(await post(old, "/logout"))
        success(await login(other, SECOND))


async def test_resend_and_password_retry_limits(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.sign_in("alice")
        success(await post(c, "/logout"))
        env.offset += 14
        r = await post(c, "/auth/challenges", {"purpose": "reset", "email": EMAIL})
        assert r.status_code == 429 and 44 <= int(r.headers.get("retry-after", 0)) <= 46
        for _ in range(5):
            assert (await login(c, SECOND)).status_code == 401
        assert (await login(c)).status_code == 429
        env.offset += 3600
    async with env.run():
        new_window = await env.client()
        remaining = await login(new_window, email=EMAIL.upper())
        assert remaining.status_code == 429
        assert 3590 <= int(remaining.headers["retry-after"]) <= 3600
        env.offset += 3610
        success(await login(new_window))


async def test_password_reset_during_web_login_cannot_restore_a_stale_session(
    tmp_path, monkeypatch
):
    import asyncio
    from gateway.protocol import Peer

    env = Campus(tmp_path)
    async with env.run():
        c = await env.sign_in("alice")
        success(await post(c, "/logout"))
        env.offset += 61
        phone = await env.client()
        reset = await env.challenge(phone, "alice", "reset")
        waiting, resume = asyncio.Event(), asyncio.Event()
        original = Peer.connect

        async def delayed(*args, **kwargs):
            peer = await original(*args, **kwargs)
            waiting.set()
            await resume.wait()
            return peer

        monkeypatch.setattr(Peer, "connect", staticmethod(delayed))
        pending = asyncio.create_task(login(c))
        try:
            await asyncio.wait_for(waiting.wait(), 4)
            success(await post(phone, "/auth/reset", dict(reset, password=SECOND)))
        finally:
            resume.set()
        assert (await pending).status_code == 401
        assert (await c.get("/api/me")).status_code == 401
        success(await login(c, SECOND))


async def test_fifth_failure_explains_wait_otp_login_and_reset_still_work(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.sign_in("alice")
        success(await post(c, "/logout"))
        env.offset += 61
        for _ in range(5):
            last = await login(c, SECOND)
            assert last.status_code == 401
        assert int(last.headers.get("retry-after", 0)) == 7200
        assert "忘记密码" in last.json()["detail"]
        assert (await login(c)).status_code == 429
        proof = await env.challenge(c, "alice", "login")
        assert success(await post(c, "/auth/verify", proof))["username"] == "alice"
        success(await post(c, "/logout"))
        env.offset += 61
        assert (await login(c)).status_code == 429
        reset = await env.challenge(c, "alice", "reset")
        success(await post(c, "/auth/reset", dict(reset, password=SECOND)))
        assert success(await login(c, SECOND))["username"] == "alice"


async def test_five_incorrect_codes_only_exhaust_the_current_challenge(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.sign_in("alice")
        success(await post(c, "/logout"))
        env.offset += 61
        challenge = await env.challenge(c, "alice", "login")
        wrong = dict(
            challenge, code=str((int(challenge["code"]) + 1) % 1000000).zfill(6)
        )
        for _ in range(5):
            error = await post(c, "/auth/verify", wrong)
            assert error.status_code == 401
        assert "重新获取" in error.json()["detail"]
        assert (await post(c, "/auth/verify", challenge)).status_code == 401
        success(await login(c))
        success(await post(c, "/logout"))
        env.offset += 61
        success(await post(c, "/auth/verify", await env.challenge(c, "alice", "login")))


async def test_four_failures_then_success_or_time_gap_do_not_trigger_lock(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        c = await env.sign_in("alice")
        success(await post(c, "/logout"))
        for block in range(3):
            for _ in range(4):
                assert (await login(c, SECOND)).status_code == 401
            if block == 1:
                env.offset += 301
            else:
                success(await login(c))
                success(await post(c, "/logout"))
