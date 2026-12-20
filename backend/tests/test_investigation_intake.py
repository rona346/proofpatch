from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from shutil import rmtree

import pytest
from app.artifacts.intake import MAX_FILE_BYTES, MAX_FILES
from fastapi.testclient import TestClient

from conftest import create_test_app


@pytest.fixture
def artifact_root() -> Iterator[Path]:
    root = Path(".test-artifacts").resolve()
    rmtree(root, ignore_errors=True)
    yield root
    rmtree(root, ignore_errors=True)


@pytest.fixture
def client(tmp_path, artifact_root, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "proofpatch.sqlite3"))
    monkeypatch.setenv("PROOFPATCH_ARTIFACTS_PATH", str(artifact_root))
    with TestClient(create_test_app()) as test_client:
        yield test_client


def intake_request(client: TestClient, files: list[tuple[str, tuple[str, bytes, str]]]):
    return client.post(
        "/api/investigations",
        data={"error_log": "ValueError: sample failure"},
        files=files,
    )


def test_accepts_allowed_text_files_and_returns_bounded_previews(client, artifact_root) -> None:
    response = intake_request(
        client,
        [
            ("source_files", ("app.py", b"def greet():\n    return 'hello'\n", "text/x-python")),
            (
                "source_files",
                ("client.js", b"export const ready = true;", "application/javascript"),
            ),
            ("source_files", ("view.jsx", b"export const View = () => null;", "text/jsx")),
            ("source_files", ("types.ts", b"export type Status = 'ready';", "text/typescript")),
            (
                "source_files",
                ("widget.tsx", b"export const Widget = () => <div />;", "text/typescript"),
            ),
            ("source_files", ("config.json", b'{"enabled": true}', "application/json")),
            ("source_files", ("notes.txt", b"observed during local run", "text/plain")),
        ],
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "received"
    assert [artifact["name"] for artifact in body["files"]] == [
        "app.py",
        "client.js",
        "view.jsx",
        "types.ts",
        "widget.tsx",
        "config.json",
        "notes.txt",
    ]
    assert body["files"][0]["preview"] == "def greet():\n    return 'hello'\n"
    assert body["files"][0]["sha256"]
    assert any(item["type"] == "exception" for item in body["evidence"])
    stored_files = list(artifact_root.rglob("*"))
    assert any(path.is_file() for path in stored_files)
    assert not any(path.name == "app.py" for path in stored_files)


@pytest.mark.parametrize("filename", ["payload.exe", "script.sh", "archive.zip"])
def test_rejects_unsupported_extensions(client, filename) -> None:
    response = intake_request(
        client,
        [("source_files", (filename, b"not accepted", "text/plain"))],
    )

    assert response.status_code == 422
    assert response.json()["error"] == "invalid_intake"
    assert "Unsupported file type" in response.json()["message"]


def test_rejects_empty_and_oversized_files(client) -> None:
    empty_response = intake_request(
        client,
        [("source_files", ("empty.py", b"", "text/x-python"))],
    )
    oversized_response = intake_request(
        client,
        [("source_files", ("large.py", b"x" * (MAX_FILE_BYTES + 1), "text/x-python"))],
    )

    assert empty_response.status_code == 422
    assert "empty" in empty_response.json()["message"]
    assert oversized_response.status_code == 413
    assert "1 MiB" in oversized_response.json()["message"]


def test_rejects_malformed_and_unsafe_requests(client) -> None:
    malformed_response = client.post("/api/investigations", json={"error_log": "missing files"})
    unsafe_name_response = intake_request(
        client,
        [("source_files", ("C:secret.py", b"x = 1", "text/x-python"))],
    )
    invalid_json_response = intake_request(
        client,
        [("source_files", ("config.json", b"{not json}", "application/json"))],
    )

    assert malformed_response.status_code == 422
    assert malformed_response.json()["error"] == "malformed_request"
    assert unsafe_name_response.status_code == 422
    assert "paths" in unsafe_name_response.json()["message"]
    assert invalid_json_response.status_code == 422
    assert "valid JSON" in invalid_json_response.json()["message"]


def test_rejects_file_count_and_total_request_limits(client) -> None:
    too_many = [
        ("source_files", (f"file-{index}.py", b"x = 1", "text/x-python"))
        for index in range(MAX_FILES + 1)
    ]
    too_large_total = [
        ("source_files", (f"file-{index}.txt", b"a" * MAX_FILE_BYTES, "text/plain"))
        for index in range(6)
    ]

    count_response = intake_request(client, too_many)
    total_response = intake_request(client, too_large_total)

    assert count_response.status_code == 422
    assert "No more than" in count_response.json()["message"]
    assert total_response.status_code == 413
    assert total_response.json()["error"] == "payload_too_large"


def test_rejects_binary_content_and_unexpected_content_type(client) -> None:
    binary_response = intake_request(
        client,
        [("source_files", ("source.py", b"print('x')\x00", "text/x-python"))],
    )
    media_type_response = intake_request(
        client,
        [("source_files", ("source.py", b"print('x')", "image/png"))],
    )

    assert binary_response.status_code == 415
    assert "not a text file" in binary_response.json()["message"]
    assert media_type_response.status_code == 415
    assert "unsupported content type" in media_type_response.json()["message"]
