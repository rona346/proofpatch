from __future__ import annotations

import json

import httpx
import pytest
from app.ai.openrouter import OpenRouterClient, OpenRouterError
from app.ai.service import AnalysisService, AnalysisValidationError, create_analysis_service
from app.artifacts.intake import StoredArtifact
from app.db.sqlite import initialize_database
from app.evidence.extractor import EvidenceRecord
from app.investigations.repository import InvestigationRepository
from app.settings import get_settings
from fastapi.testclient import TestClient

from conftest import create_test_app


def evidence() -> EvidenceRecord:
    return EvidenceRecord(
        id="ev_known",
        type="exception",
        source_artifact_id=None,
        file_reference=None,
        start_line=1,
        end_line=1,
        content="ValueError: invalid input",
        extraction_method="exception_line_pattern",
    )


def transport_with_content(content: object, status_code: int = 200) -> httpx.MockTransport:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"choices": [{"message": {"content": content}}]})

    return httpx.MockTransport(handler)


def test_analysis_accepts_schema_valid_hypotheses_and_bounds_prompt() -> None:
    content = json.dumps(
        {
            "hypotheses": [
                {
                    "claim": "Input validation may be missing.",
                    "rationale": "The exception records invalid input.",
                    "evidence_ids": ["ev_known"],
                    "confidence": "low",
                }
            ]
        }
    )
    client = OpenRouterClient("test-key", "test-model", 1, transport_with_content(content))

    hypotheses = AnalysisService(client).analyze([evidence()])

    assert hypotheses[0].evidence_ids == ["ev_known"]
    assert hypotheses[0].claim == "Input validation may be missing."


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps({"hypotheses": [{"claim": "missing fields"}]}),
        json.dumps({"extra": []}),
    ],
)
def test_analysis_rejects_malformed_structured_output(content: str) -> None:
    service = AnalysisService(
        OpenRouterClient("test-key", "test-model", 1, transport_with_content(content))
    )

    with pytest.raises((AnalysisValidationError, OpenRouterError)):
        service.analyze([evidence()])


def test_analysis_rejects_unknown_evidence_references() -> None:
    content = json.dumps(
        {
            "hypotheses": [
                {
                    "claim": "Unsupported claim",
                    "rationale": "Unsupported reference",
                    "evidence_ids": ["ev_unknown"],
                    "confidence": "low",
                }
            ]
        }
    )
    service = AnalysisService(
        OpenRouterClient("test-key", "test-model", 1, transport_with_content(content))
    )

    with pytest.raises(AnalysisValidationError, match="unavailable evidence"):
        service.analyze([evidence()])


@pytest.mark.parametrize(
    ("status_code", "expected_code"),
    [(429, "provider_rate_limited"), (500, "provider_error")],
)
def test_openrouter_http_errors_are_safe_and_classified(
    status_code: int, expected_code: str
) -> None:
    client = OpenRouterClient("secret-key", "model", 1, transport_with_content({}, status_code))
    with pytest.raises(OpenRouterError) as provider_error:
        client.complete_json("prompt")
    assert provider_error.value.code == expected_code
    assert "secret-key" not in provider_error.value.message

    def timeout_handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    timed_out = OpenRouterClient("secret-key", "model", 1, httpx.MockTransport(timeout_handler))
    with pytest.raises(OpenRouterError) as timeout_error:
        timed_out.complete_json("prompt")
    assert timeout_error.value.code == "provider_timeout"


def test_missing_key_and_analysis_endpoint_persist_unverified_hypotheses(
    tmp_path, monkeypatch
) -> None:
    database_path = tmp_path / "proofpatch.sqlite3"
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(database_path))
    monkeypatch.delenv("PROOFPATCH_OPENROUTER_API_KEY", raising=False)
    initialize_database(database_path)
    artifact = StoredArtifact("artifact-1", "source.py", 8, "", False, "a" * 64)
    InvestigationRepository(database_path).create(
        "investigation-1", [artifact], [evidence()], owner_id="owner"
    )

    with pytest.raises(AnalysisValidationError) as missing_key_error:
        create_analysis_service(get_settings())
    assert missing_key_error.value.code == "analysis_unavailable"

    with TestClient(create_test_app()) as client:
        unavailable = client.post("/api/investigations/investigation-1/analyze")
    assert unavailable.status_code == 503
    assert unavailable.json()["detail"] == "AI analysis is not configured for this server."

    class FakeService:
        def analyze(self, _: list[EvidenceRecord]):
            return [
                type(
                    "Hypothesis",
                    (),
                    {
                        "claim": "Possible input mismatch.",
                        "rationale": "The observed exception mentions invalid input.",
                        "evidence_ids": ["ev_known"],
                        "confidence": "low",
                    },
                )()
            ]

    monkeypatch.setattr(
        "app.api.routes.investigations.create_analysis_service", lambda _: FakeService()
    )
    with TestClient(create_test_app()) as client:
        analysis = client.post("/api/investigations/investigation-1/analyze")
        detail = client.get("/api/investigations/investigation-1")
        unknown = client.post("/api/investigations/not-real/analyze")

    assert analysis.status_code == 200
    assert analysis.json()[0]["status"] == "unverified"
    assert detail.json()["hypotheses"][0]["evidence_ids"] == ["ev_known"]
    assert unknown.status_code == 404
