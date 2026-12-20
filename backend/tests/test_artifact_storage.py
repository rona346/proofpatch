from __future__ import annotations

import asyncio
import hashlib
from io import BytesIO

import pytest
from app.artifacts.intake import (
    IntakeValidationError,
    S3ArtifactStore,
    StoredArtifact,
    ValidatedArtifact,
)
from fastapi import UploadFile


class FakeBody:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.closed = False

    def read(self, limit: int) -> bytes:
        return self.content[:limit]

    def close(self) -> None:
        self.closed = True


class FakeS3Client:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.put_keys: list[str] = []
        self.deleted_keys: list[str] = []
        self.fail_on_put = False

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str) -> None:
        del Bucket, ContentType
        if self.fail_on_put and len(self.put_keys) == 1:
            raise RuntimeError("simulated upload failure")
        self.objects[Key] = Body
        self.put_keys.append(Key)

    def get_object(self, *, Bucket: str, Key: str):
        del Bucket
        if Key not in self.objects:
            raise RuntimeError("missing object")
        return {"Body": FakeBody(self.objects[Key])}

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        del Bucket
        self.deleted_keys.append(Key)
        self.objects.pop(Key, None)


def artifact(content: bytes = b"print('safe')\n") -> ValidatedArtifact:
    return ValidatedArtifact("app.py", ".py", content, content.decode("utf-8"))


def stored(content: bytes = b"print('safe')\n") -> StoredArtifact:
    return StoredArtifact(
        "artifact-1",
        "app.py",
        len(content),
        "",
        False,
        hashlib.sha256(content).hexdigest(),
    )


def store(client: FakeS3Client) -> S3ArtifactStore:
    return S3ArtifactStore(
        "https://s3.example.test",
        "private",
        "us-east-1",
        "key",
        "secret",
        client=client,
    )


def test_s3_upload_read_and_delete_use_private_generated_key() -> None:
    client = FakeS3Client()
    artifact_store = store(client)

    investigation_id, artifacts = artifact_store.store([artifact()])
    assert investigation_id
    assert len(client.put_keys) == 1
    assert client.put_keys[0].startswith(f"investigations/{investigation_id}/artifacts/")
    assert artifact_store.read_text(investigation_id, artifacts[0]) == "print('safe')\n"

    artifact_store.delete(investigation_id, artifacts)
    assert client.deleted_keys == client.put_keys


def test_s3_missing_object_and_checksum_mismatch_fail_closed() -> None:
    client = FakeS3Client()
    artifact_store = store(client)
    missing = stored()
    with pytest.raises(IntakeValidationError):
        artifact_store.read_text("investigation-1", missing)

    _, artifacts = artifact_store.store([artifact()])
    client.objects[client.put_keys[0]] = b"tampered\n"
    with pytest.raises(IntakeValidationError):
        artifact_store.read_text("investigation-1", artifacts[0])


def test_s3_rejects_unsafe_storage_keys_and_oversized_objects() -> None:
    with pytest.raises(IntakeValidationError):
        S3ArtifactStore._key("../escape", "artifact-1", ".py")
    with pytest.raises(IntakeValidationError):
        S3ArtifactStore._key("investigation-1", "../escape", ".py")

    content = b"x" * (1024 * 1024 + 1)
    client = FakeS3Client()
    artifact_store = store(client)
    investigation_id, artifacts = artifact_store.store([artifact(content)])
    with pytest.raises(IntakeValidationError):
        artifact_store.read_text(investigation_id, artifacts[0])


def test_s3_partial_upload_is_cleaned_up_on_failure() -> None:
    client = FakeS3Client()
    client.fail_on_put = True
    artifact_store = store(client)

    with pytest.raises(IntakeValidationError):
        artifact_store.store([artifact(), artifact(b"second\n")])
    assert client.deleted_keys == client.put_keys
    assert client.objects == {}


def test_intake_rolls_back_objects_when_database_persistence_fails(monkeypatch) -> None:
    from app.api.routes.investigations import create_investigation_intake

    class FakeStore:
        def __init__(self) -> None:
            self.deleted: tuple[str, list[StoredArtifact]] | None = None

        def store(self, artifacts):
            del artifacts
            return "investigation-1", [stored()]

        def delete(self, investigation_id, artifacts):
            self.deleted = (investigation_id, artifacts)

    artifact_store = FakeStore()

    class FailingRepository:
        def create(self, *args, **kwargs):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(
        "app.api.routes.investigations.create_artifact_store", lambda settings: artifact_store
    )
    monkeypatch.setattr(
        "app.api.routes.investigations.create_repository", lambda settings: FailingRepository()
    )
    upload = UploadFile(
        file=BytesIO(b"print('safe')\n"),
        filename="app.py",
        headers={"content-type": "text/x-python"},
    )

    with pytest.raises(RuntimeError, match="database unavailable"):
        asyncio.run(create_investigation_intake("ValueError: sample", [upload]))
    assert artifact_store.deleted is not None
    assert artifact_store.deleted[0] == "investigation-1"
