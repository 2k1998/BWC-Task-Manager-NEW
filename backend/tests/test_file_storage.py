"""Tests for app.services.file_storage (local disk + Cloudflare R2 backends).

R2 is exercised through a small in-memory fake of the boto3 S3 client, so the
tests need no network or credentials.
"""
import io

import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody

from app.core.config import settings
from app.services import file_storage


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = (bytes(Body), ContentType)

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "nope"}}, "GetObject")
        data, _ = self.objects[(Bucket, Key)]
        return {"Body": StreamingBody(io.BytesIO(data), len(data))}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)


@pytest.fixture
def local_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"):
        monkeypatch.setattr(settings, name, "")
    return tmp_path / "uploads"


@pytest.fixture
def r2_storage(monkeypatch):
    monkeypatch.setattr(settings, "R2_ACCOUNT_ID", "acct")
    monkeypatch.setattr(settings, "R2_ACCESS_KEY_ID", "key")
    monkeypatch.setattr(settings, "R2_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setattr(settings, "R2_BUCKET", "bwc-uploads")
    fake = FakeS3()
    monkeypatch.setattr(file_storage, "_r2_client", lambda: fake)
    return fake


def _read(storage_path):
    return b"".join(file_storage.open_stream(storage_path))


def test_local_roundtrip(local_storage):
    path = file_storage.save_bytes(b"hello", "abc", "text/plain")
    assert path == str(local_storage / "abc")
    assert _read(path) == b"hello"
    file_storage.delete(path)
    assert not (local_storage / "abc").exists()
    with pytest.raises(file_storage.StoredFileMissing):
        file_storage.open_stream(path)


def test_local_delete_missing_is_noop(local_storage):
    file_storage.delete(str(local_storage / "never-existed"))
    file_storage.delete(None)
    file_storage.delete("")


def test_r2_disabled_unless_all_settings_present(r2_storage, monkeypatch):
    assert file_storage.r2_enabled()
    monkeypatch.setattr(settings, "R2_BUCKET", "")
    assert not file_storage.r2_enabled()


def test_r2_roundtrip(r2_storage):
    path = file_storage.save_bytes(b"x" * 200_000, "doc-1", "application/pdf")
    assert path == "r2://doc-1"
    assert r2_storage.objects[("bwc-uploads", "doc-1")][1] == "application/pdf"
    assert _read(path) == b"x" * 200_000
    file_storage.delete(path)
    assert ("bwc-uploads", "doc-1") not in r2_storage.objects


def test_r2_missing_object_raises_before_streaming(r2_storage):
    with pytest.raises(file_storage.StoredFileMissing):
        file_storage.open_stream("r2://gone")


def test_legacy_local_rows_still_readable_after_switch_to_r2(tmp_path, r2_storage):
    """Rows written before R2 was enabled keep pointing at local disk."""
    legacy = tmp_path / "old-file"
    legacy.write_bytes(b"legacy bytes")
    assert _read(str(legacy)) == b"legacy bytes"
    file_storage.delete(str(legacy))
    assert not legacy.exists()
    assert r2_storage.objects == {}
