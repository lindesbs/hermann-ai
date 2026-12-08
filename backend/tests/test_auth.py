from datetime import UTC, datetime

from sqlalchemy import select
from typer.testing import CliRunner

from app.cli import app as cli
from app.models import ApiToken


async def test_health_without_token(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_no_token(client):
    assert (await client.get("/conversations")).status_code == 401


async def test_wrong_token(client, token):
    r = await client.get("/conversations", headers={"Authorization": "Bearer falsch"})
    assert r.status_code == 401


async def test_valid_token_updates_last_used(client, token, session):
    r = await client.get("/conversations", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    t = await session.scalar(select(ApiToken).where(ApiToken.name == "test"))
    assert t.last_used_at is not None


async def test_revoked_token(client, token, session):
    t = await session.scalar(select(ApiToken).where(ApiToken.name == "test"))
    t.revoked_at = datetime.now(UTC)
    await session.commit()
    r = await client.get("/conversations", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


def test_cli_token_create_list_revoke():
    # sync-Test: die CLI nutzt asyncio.run mit eigener Engine
    runner = CliRunner()
    r = runner.invoke(cli, ["token", "create", "cli-pc"])
    assert r.exit_code == 0, r.output
    plain = r.output.strip().splitlines()[-1]
    assert len(plain) >= 40

    assert runner.invoke(cli, ["token", "create", "cli-pc"]).exit_code == 1  # Name doppelt

    r = runner.invoke(cli, ["token", "list"])
    assert "cli-pc" in r.output and "aktiv" in r.output and plain not in r.output

    r = runner.invoke(cli, ["token", "revoke", "cli-pc"])
    assert r.exit_code == 0, r.output
    assert "widerrufen" in runner.invoke(cli, ["token", "list"]).output
    assert runner.invoke(cli, ["token", "revoke", "gibtsnicht"]).exit_code == 1


async def test_cli_token_works_for_api(client):
    import asyncio

    r = await asyncio.to_thread(CliRunner().invoke, cli, ["token", "create", "api-pc"])
    plain = r.output.strip().splitlines()[-1]
    assert (await client.get("/conversations", headers={"Authorization": f"Bearer {plain}"})).status_code == 200
