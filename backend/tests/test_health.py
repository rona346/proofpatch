from app.main import create_app
from fastapi.testclient import TestClient


def test_health_check_returns_ok(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PROOFPATCH_DATABASE_PATH", str(tmp_path / "proofpatch.sqlite3"))
    monkeypatch.setenv("PROOFPATCH_ARTIFACTS_PATH", str(tmp_path / "artifacts"))

    with TestClient(create_app()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert (tmp_path / "proofpatch.sqlite3").exists()
