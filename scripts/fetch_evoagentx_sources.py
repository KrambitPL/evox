"""Fetch the exact public issue sources used by the locked corpus for human review."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request, urlopen

ISSUE_NUMBERS = (87, 90, 93, 102, 112, 199, 209, 212, 213, 223, 224, 231, 233, 234, 238)
API_ROOT = "https://api.github.com/repos/EvoAgentX/EvoAgentX/issues"
TIMELINE_ACCEPT = "application/vnd.github+json"


def _get_json(url: str) -> object:
    request = Request(url, headers={"Accept": TIMELINE_ACCEPT})
    with urlopen(request, timeout=30) as response:  # nosec B310: fixed GitHub HTTPS endpoint
        return json.load(response)


def _resolution_evidence(number: int) -> list[str]:
    timeline = _get_json(f"{API_ROOT}/{number}/timeline?per_page=100")
    if not isinstance(timeline, list):
        raise ValueError(f"issue {number} timeline response is not a list")
    evidence = []
    for event in timeline:
        if not isinstance(event, dict) or event.get("event") != "closed":
            continue
        event_url = event.get("url")
        if isinstance(event_url, str):
            evidence.append(event_url)
        commit_url = event.get("commit_url")
        if isinstance(commit_url, str):
            evidence.append(commit_url)
    if not evidence:
        raise ValueError(f"issue {number} has no closed timeline event")
    return sorted(set(evidence))


def fetch_issue(number: int) -> dict[str, object]:
    issue = _get_json(f"{API_ROOT}/{number}")
    if not isinstance(issue, dict):
        raise ValueError(f"issue {number} response is not an object")
    if (
        issue.get("state") != "closed"
        or issue.get("state_reason") != "completed"
        or issue.get("pull_request")
    ):
        raise ValueError(f"issue {number} is not a completed closed non-PR issue")
    if issue.get("html_url") != f"https://github.com/EvoAgentX/EvoAgentX/issues/{number}":
        raise ValueError(f"issue {number} has an unexpected URL")
    closed_by = issue.get("closed_by")
    if not isinstance(closed_by, dict) or not isinstance(closed_by.get("login"), str):
        raise ValueError(f"issue {number} has no closing GitHub account")
    return {
        "number": issue["number"],
        "title": issue["title"],
        "url": issue["html_url"],
        "state": issue["state"],
        "state_reason": issue["state_reason"],
        "closed_at": issue["closed_at"],
        "closed_by": {"login": closed_by["login"]},
        "body": issue["body"],
        "resolution_evidence_urls": _resolution_evidence(number),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = {
        "repository": "EvoAgentX/EvoAgentX",
        "retrieved_at": datetime.now(UTC).isoformat(),
        "issues": [fetch_issue(number) for number in ISSUE_NUMBERS],
    }
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    args.output.write_text(serialized, encoding="utf-8")


if __name__ == "__main__":
    main()
