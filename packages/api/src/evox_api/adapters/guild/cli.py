"""Bounded argument-vector interface to Guild.ai's authenticated CLI."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from .publication import GuildReleaseState, GuildSettings


class GuildCliError(RuntimeError):
    """Safe Guild CLI failure that never exposes provider output."""


class GuildCommandRunner(Protocol):
    async def run(self, argv: tuple[str, ...], *, cwd: Path, timeout: float) -> str: ...


class AsyncGuildCommandRunner:
    async def run(self, argv: tuple[str, ...], *, cwd: Path, timeout: float) -> str:
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(cwd),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except (OSError, TimeoutError) as error:
            raise GuildCliError("Guild CLI execution failed.") from error
        if process.returncode != 0:
            raise GuildCliError("Guild CLI execution failed.")
        try:
            return stdout.decode("utf-8")
        except UnicodeDecodeError as error:
            raise GuildCliError("Guild CLI returned an invalid receipt.") from error


class GuildCliPublicationClient:
    """Official-CLI publication boundary with authenticated state reconciliation."""

    def __init__(
        self,
        *,
        settings: GuildSettings,
        package_dir: Path,
        runner: GuildCommandRunner | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not package_dir.is_absolute() or timeout_seconds <= 0 or timeout_seconds > 120:
            raise GuildCliError("Guild CLI configuration is invalid.")
        self._settings = settings
        self._package_dir = package_dir
        self._runner = runner or AsyncGuildCommandRunner()
        self._timeout_seconds = timeout_seconds

    async def publish(
        self, *, release_id: str, immutable_policy_digest: str
    ) -> GuildReleaseState:
        await self._require_authentication()
        saved = await self._command(
            "agent",
            "save",
            *self._identity_args(),
            "--release-id",
            release_id,
            "--immutable-policy-digest",
            immutable_policy_digest,
        )
        if saved.get("saved") is not True:
            raise GuildCliError("Guild save receipt is invalid.")
        published = await self._command(
            "agent",
            "publish",
            *self._identity_args(),
            "--release-id",
            release_id,
        )
        if published.get("published") is not True:
            raise GuildCliError("Guild publish receipt is invalid.")
        state = self._parse_state(await self._command("agent", "get", *self._identity_args()))
        versions = await self._command("agent", "versions", *self._identity_args())
        if not isinstance(versions.get("versions"), list):
            raise GuildCliError("Guild versions receipt is invalid.")
        return state

    async def active_release(self) -> GuildReleaseState | None:
        await self._require_authentication()
        receipt = await self._command("agent", "get", *self._identity_args())
        if receipt.get("release_id") is None and receipt.get("active") is None:
            if receipt.get("exists") is False:
                return None
        return self._parse_state(receipt)

    async def activate(self, *, release_id: str) -> GuildReleaseState:
        await self._require_authentication()
        activated = await self._command(
            "agent", "activate", *self._identity_args(), "--release-id", release_id
        )
        if activated.get("activated") is not True:
            raise GuildCliError("Guild activation receipt is invalid.")
        state = self._parse_state(await self._command("agent", "get", *self._identity_args()))
        if state.release_id != release_id:
            raise GuildCliError("Guild activated a different release.")
        return state

    async def _require_authentication(self) -> None:
        receipt = await self._command("auth", "status", include_identity=False)
        if receipt.get("authenticated") is not True:
            raise GuildCliError("Guild authentication is unavailable.")

    def _identity_args(self) -> tuple[str, ...]:
        return (
            "--workspace",
            self._settings.workspace_id,
            "--agent",
            self._settings.agent_id,
        )

    async def _command(
        self, *arguments: str, include_identity: bool = True
    ) -> dict[str, object]:
        del include_identity
        stdout = await self._runner.run(
            ("guild", *arguments, "--json"),
            cwd=self._package_dir,
            timeout=self._timeout_seconds,
        )
        try:
            receipt = json.loads(stdout)
        except json.JSONDecodeError as error:
            raise GuildCliError("Guild CLI returned an invalid receipt.") from error
        if not isinstance(receipt, dict):
            raise GuildCliError("Guild CLI returned an invalid receipt.")
        return receipt

    @staticmethod
    def _parse_state(receipt: dict[str, object]) -> GuildReleaseState:
        state_payload = receipt.get("active", receipt)
        if not isinstance(state_payload, dict):
            raise GuildCliError("Guild active-release receipt is invalid.")
        try:
            return GuildReleaseState(**state_payload)
        except (TypeError, ValidationError) as error:
            raise GuildCliError("Guild active-release receipt is invalid.") from error
