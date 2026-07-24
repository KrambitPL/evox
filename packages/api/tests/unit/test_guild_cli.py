from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from evox_api.adapters.guild import GuildCliPublicationClient, GuildSettings
from evox_api.adapters.guild.cli import GuildCliError


@dataclass
class _Runner:
    responses: list[dict[str, object]]
    calls: list[tuple[str, ...]] = field(default_factory=list)

    async def run(self, argv: tuple[str, ...], *, cwd: Path, timeout: float) -> str:
        assert cwd == Path("/configured/package")
        assert timeout == 15.0
        self.calls.append(argv)
        return json.dumps(self.responses.pop(0))


def _state(release_id: str, version: str) -> dict[str, object]:
    return {
        "workspace_id": "workspace-evox",
        "agent_id": "agent-evox",
        "release_id": release_id,
        "version": version,
        "immutable_policy_digest": "a" * 64,
        "rollback_release_id": "release-old" if release_id == "release-new" else None,
        "status": "published",
    }


def test_guild_cli_publishes_then_reads_the_machine_receipt() -> None:
    runner = _Runner(
        responses=[
            {"authenticated": True},
            {"saved": True},
            {"published": True},
            _state("release-new", "system-v2"),
            {"versions": [_state("release-old", "system-v1")]},
        ]
    )
    client = GuildCliPublicationClient(
        settings=GuildSettings(workspace_id="workspace-evox", agent_id="agent-evox"),
        package_dir=Path("/configured/package"),
        runner=runner,
        timeout_seconds=15.0,
    )

    state = asyncio.run(
        client.publish(release_id="release-new", immutable_policy_digest="a" * 64)
    )

    assert state.release_id == "release-new"
    assert state.rollback_release_id == "release-old"
    assert runner.calls == [
        ("guild", "auth", "status", "--json"),
        (
            "guild",
            "agent",
            "save",
            "--workspace",
            "workspace-evox",
            "--agent",
            "agent-evox",
            "--release-id",
            "release-new",
            "--immutable-policy-digest",
            "a" * 64,
            "--json",
        ),
        (
            "guild",
            "agent",
            "publish",
            "--workspace",
            "workspace-evox",
            "--agent",
            "agent-evox",
            "--release-id",
            "release-new",
            "--json",
        ),
        (
            "guild",
            "agent",
            "get",
            "--workspace",
            "workspace-evox",
            "--agent",
            "agent-evox",
            "--json",
        ),
        (
            "guild",
            "agent",
            "versions",
            "--workspace",
            "workspace-evox",
            "--agent",
            "agent-evox",
            "--json",
        ),
    ]


def test_guild_cli_activates_exactly_the_requested_release() -> None:
    runner = _Runner(
        responses=[
            {"authenticated": True},
            {"activated": True},
            _state("release-old", "system-v1"),
        ]
    )
    client = GuildCliPublicationClient(
        settings=GuildSettings(workspace_id="workspace-evox", agent_id="agent-evox"),
        package_dir=Path("/configured/package"),
        runner=runner,
        timeout_seconds=15.0,
    )

    state = asyncio.run(client.activate(release_id="release-old"))

    assert state.release_id == "release-old"
    assert runner.calls[1] == (
        "guild",
        "agent",
        "activate",
        "--workspace",
        "workspace-evox",
        "--agent",
        "agent-evox",
        "--release-id",
        "release-old",
        "--json",
    )


def test_guild_cli_fails_closed_on_auth_or_receipt_errors() -> None:
    unauthenticated = GuildCliPublicationClient(
        settings=GuildSettings(workspace_id="workspace-evox", agent_id="agent-evox"),
        package_dir=Path("/configured/package"),
        runner=_Runner(responses=[{"authenticated": False}]),
        timeout_seconds=15.0,
    )
    malformed = GuildCliPublicationClient(
        settings=GuildSettings(workspace_id="workspace-evox", agent_id="agent-evox"),
        package_dir=Path("/configured/package"),
        runner=_Runner(responses=[{"authenticated": True}, {"unexpected": True}]),
        timeout_seconds=15.0,
    )

    with pytest.raises(GuildCliError, match="authentication"):
        asyncio.run(unauthenticated.active_release())
    with pytest.raises(GuildCliError, match="receipt"):
        asyncio.run(malformed.active_release())
