import pytest

from test_campus_architecture import Campus, post, success


@pytest.mark.asyncio
async def test_isolated_limit_keeps_default_and_releases_slot(tmp_path):
    env = Campus(tmp_path)
    async with env.run(session_limit=1):
        first = await env.sign_in("first")
        client = await env.client()
        ticket = await env.challenge(client, "second", "register")
        refused = await post(client, "/auth/verify", ticket)
        assert refused.status_code == 429
        success(await post(first, "/logout"))
        success(await post(client, "/auth/verify", ticket))
