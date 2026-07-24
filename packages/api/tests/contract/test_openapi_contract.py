import json
from asyncio import run
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from evox_api.domain.errors import DomainError, ImmutablePolicyViolation
from evox_api.main import create_app, domain_error_response

EXPECTED_PATHS = {
    "/v1/missions",
    "/v1/missions/{id}",
    "/v1/missions/{id}/forge",
    "/v1/systems/{id}/runs",
    "/v1/systems/{id}/evaluations",
    "/v1/systems/{id}/evolutions",
    "/v1/jobs/{id}",
    "/v1/candidates/{id}",
    "/v1/candidates/{id}/promote",
    "/v1/releases/{id}/rollback",
    "/v1/runs/{id}/feedback",
    "/v1/integrations/health",
}


def test_openapi_surface_matches_the_frozen_contract_fixture() -> None:
    app = create_app()
    fixture_path = Path(__file__).parents[2] / "fixtures" / "openapi.json"
    document = app.openapi()
    public_surface = {
        "openapi": document["openapi"],
        "info": document["info"],
        "paths": {path: sorted(operations) for path, operations in document["paths"].items()},
    }

    assert set(document["paths"]) == EXPECTED_PATHS
    assert json.loads(fixture_path.read_text()) == public_surface


def test_integration_health_does_not_construct_a_persistence_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def report_health() -> dict[str, list[dict[str, str]]]:
        return {"services": [{"name": "Pioneer", "status": "unavailable", "detail": "Absent."}]}

    monkeypatch.setattr("evox_api.main.integration_health", report_health)
    health_route = next(
        route for route in create_app().routes if route.path == "/v1/integrations/health"
    )

    assert run(health_route.endpoint()) == {
        "services": [{"name": "Pioneer", "status": "unavailable", "detail": "Absent."}]
    }


def test_unconfigured_persistence_endpoints_and_readiness_fail_closed() -> None:
    app = create_app()
    mission_route = next(route for route in app.routes if route.path == "/v1/missions/{id}")

    with pytest.raises(DomainError) as error:
        run(mission_route.endpoint("mission_001"))

    assert error.value.payload().model_dump() == {
        "code": "integration_unavailable",
        "message": "Persistence integration is not configured.",
        "details": {"integration": "persistence"},
    }
    with pytest.raises(HTTPException) as readiness_error:
        run(next(route for route in app.routes if route.path == "/readyz").endpoint())
    assert readiness_error.value.status_code == 503
    assert TestClient(app).get("/readyz").status_code == 503


def test_immutable_policy_violation_serializes_as_a_conflict_response() -> None:
    request = Request({"type": "http", "method": "POST", "path": "/v1/systems/system_1"})
    response = run(domain_error_response(request, ImmutablePolicyViolation("a" * 64, "b" * 64)))

    assert response.status_code == 409
    assert json.loads(response.body) == {
        "code": "immutable_policy_violation",
        "message": "immutable_policy_digest does not match the mission policy.",
        "details": {"expected_digest": "a" * 64, "received_digest": "b" * 64},
    }
