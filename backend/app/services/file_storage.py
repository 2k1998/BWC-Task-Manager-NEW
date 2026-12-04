"""Where uploaded files live.

Two backends, chosen by config:

* **Cloudflare R2** (S3-compatible) when R2_ACCOUNT_ID, R2_ACCESS_KEY_ID,
  R2_SECRET_ACCESS_KEY and R2_BUCKET are all set. Use this in production:
  Render's own filesystem is wiped on every redeploy.
* **Local disk** under UPLOAD_DIR otherwise (local development, tests).

`documents.storage_path` records where each file went:

* ``r2://<key>``  -> object ``<key>`` in the configured R2 bucket
* anything else   -> a path on local disk (all rows written before R2 existed)

Reads and deletes dispatch on that prefix, not on the current config, so rows
written before the switch keep working wherever their bytes still are.
"""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

R2_PREFIX = "r2://"
CHUNK_SIZE = 64 * 1024


class StoredFileMissing(Exception):
    """The bytes behind a storage_path are gone (or were never there)."""


def r2_enabled() -> bool:
    return all(
        (
            settings.R2_ACCOUNT_ID,
            settings.R2_ACCESS_KEY_ID,
            settings.R2_SECRET_ACCESS_KEY,
            settings.R2_BUCKET,
        )
    )


@lru_cache(maxsize=1)
def _r2_client():
    # Imported lazily so local dev without R2 doesn't pay boto3's import cost.
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        region_name="auto",
        config=Config(
            # Cloudflare's guidance for recent boto3: only send/validate
            # checksums when the operation requires them.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def _is_r2(storage_path: str) -> bool:
    return storage_path.startswith(R2_PREFIX)


def _r2_key(storage_path: str) -> str:
    return storage_path[len(R2_PREFIX):]


def save_bytes(data: bytes, key: str, content_type: Optional[str] = None) -> str:
    """Store ``data`` under ``key`` and return the value for documents.storage_path.

    Blocking: call it via ``run_in_threadpool`` from ``async def`` endpoints.
    """
    if r2_enabled():
        _r2_client().put_object(
            Bucket=settings.R2_BUCKET,
            Key=key,
            Body=data,
            ContentType=content_type or "application/octet-stream",
        )
        return f"{R2_PREFIX}{key}"

    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / key
    with open(path, "wb") as f:
        f.write(data)
    return str(path)


def open_stream(storage_path: str) -> Iterator[bytes]:
    """Return an iterator over the stored file's bytes.

    Raises StoredFileMissing up front (before any bytes are sent) when the file
    is gone, so callers can still answer with a clean 404.
    """
    if _is_r2(storage_path):
        from botocore.exceptions import ClientError

        try:
            obj = _r2_client().get_object(Bucket=settings.R2_BUCKET, Key=_r2_key(storage_path))
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in ("NoSuchKey", "404", "NotFound"):
                raise StoredFileMissing(storage_path) from exc
            raise
        body = obj["Body"]

        def _iter_r2() -> Iterator[bytes]:
            try:
                yield from body.iter_chunks(chunk_size=CHUNK_SIZE)
            finally:
                body.close()

        return _iter_r2()

    if not storage_path or not os.path.exists(storage_path):
        raise StoredFileMissing(storage_path)

    def _iter_local() -> Iterator[bytes]:
        with open(storage_path, "rb") as f:
            while chunk := f.read(CHUNK_SIZE):
                yield chunk

    return _iter_local()


def delete(storage_path: Optional[str]) -> None:
    """Remove the stored bytes. Missing files are not an error.

    Other failures propagate so callers can log them; every current caller
    treats file removal as best-effort.
    """
    if not storage_path:
        return
    if _is_r2(storage_path):
        # S3/R2 DeleteObject succeeds for keys that don't exist.
        _r2_client().delete_object(Bucket=settings.R2_BUCKET, Key=_r2_key(storage_path))
        return
    if os.path.exists(storage_path):
        os.remove(storage_path)
