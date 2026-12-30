from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.document import Document
from app.models.user import User
from app.models.user_profile import UserProfile
from app.schemas.profile import ProfileResponse, ProfileUpdateRequest
from app.utils.activity_logger import log_activity

router = APIRouter(prefix="/profile", tags=["Profile"])

PROFILE_PHOTO_SOURCE = "profile"
MAX_PROFILE_PHOTO_BYTES = 5 * 1024 * 1024
_ALLOWED_IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _profile_to_response(user: User, profile: UserProfile) -> ProfileResponse:
    return ProfileResponse(
        id=user.id,
        email=user.email,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        user_type=user.user_type,
        is_active=user.is_active,
        parent_id=user.parent_id,
        created_at=user.created_at,
        updated_at=user.updated_at,
        bio=profile.bio,
        birthday=profile.birthday,
        profile_photo_url=profile.profile_photo_url,
        language=profile.language,
        profile_updated_at=profile.updated_at,
    )


def _get_or_init_profile(db: Session, user: User) -> tuple[UserProfile, bool]:
    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if profile:
        return profile, False

    profile = UserProfile(user_id=user.id)
    db.add(profile)
    return profile, True


def _upload_dir() -> Path:
    upload_dir = Path(settings.UPLOAD_DIR)
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir


def _detect_image_type(content: bytes) -> str | None:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"GIF87a") or content.startswith(b"GIF89a"):
        return "image/gif"
    if len(content) >= 12 and content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    return None


def _safe_storage_path(storage_path: str) -> Path | None:
    """Return the resolved file path only when it sits inside UPLOAD_DIR."""
    try:
        upload_root = Path(settings.UPLOAD_DIR).resolve()
        resolved = Path(storage_path).resolve()
        resolved.relative_to(upload_root)
    except (OSError, ValueError):
        return None
    return resolved


def _profile_photo_url(user_id: UUID, updated_at: datetime) -> str:
    stamp = int(updated_at.timestamp()) if updated_at else 0
    return f"/profile/{user_id}/photo?v={stamp}"


def _latest_profile_photo(db: Session, user_id: UUID) -> Document | None:
    return (
        db.query(Document)
        .filter(
            Document.uploaded_by_user_id == user_id,
            Document.source == PROFILE_PHOTO_SOURCE,
        )
        .order_by(Document.created_at.desc())
        .first()
    )


def _delete_profile_photo_files(db: Session, user_id: UUID, keep_id: UUID | None = None) -> None:
    rows = (
        db.query(Document)
        .filter(
            Document.uploaded_by_user_id == user_id,
            Document.source == PROFILE_PHOTO_SOURCE,
        )
        .all()
    )
    for document in rows:
        if keep_id is not None and document.id == keep_id:
            continue
        path = _safe_storage_path(document.storage_path)
        if path is not None and path.is_file():
            path.unlink()
        db.delete(document)


@router.get("/me", response_model=ProfileResponse)
def get_my_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profile, created = _get_or_init_profile(db=db, user=current_user)
    if created:
        db.commit()
        db.refresh(profile)
    return _profile_to_response(user=current_user, profile=profile)


@router.put("/me", response_model=ProfileResponse)
def update_my_profile(
    profile_update: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    profile, _ = _get_or_init_profile(db=db, user=current_user)

    # Only editable fields are allowed by request schema.
    # profile_photo_url is ignored here: photos are set only by POST /profile/me/photo
    # so clients cannot point avatars at arbitrary URLs.
    data = profile_update.model_dump(exclude_unset=True)
    if "bio" in data:
        profile.bio = data["bio"]
    if "birthday" in data:
        profile.birthday = data["birthday"]
    if "language" in data:
        language = data["language"]
        if language not in {"en", "el"}:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="language must be 'en' or 'el'",
            )
        profile.language = language

    # PRD: updated_at must reflect the latest update time.
    profile.updated_at = datetime.now(timezone.utc)

    db.add(profile)
    db.commit()
    db.refresh(profile)

    return _profile_to_response(user=current_user, profile=profile)


@router.post("/me/photo", response_model=ProfileResponse)
async def upload_my_profile_photo(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Store a profile picture and attach it to the current user's profile."""
    file_content = await file.read()
    file_size = len(file_content)

    if file_size == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The selected file is empty.",
        )
    if file_size > MAX_PROFILE_PHOTO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Profile photos must be 5 MB or smaller.",
        )

    detected_type = _detect_image_type(file_content)
    if detected_type is None or detected_type not in _ALLOWED_IMAGE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Profile photos must be a JPEG, PNG, WEBP, or GIF image.",
        )

    upload_dir = _upload_dir()
    storage_filename = str(uuid.uuid4())
    storage_path = upload_dir / storage_filename
    with open(storage_path, "wb") as handle:
        handle.write(file_content)

    original_name = file.filename or f"profile{_ALLOWED_IMAGE_TYPES[detected_type]}"
    document = Document(
        filename=storage_filename,
        original_filename=original_name,
        file_size_bytes=file_size,
        mime_type=detected_type,
        storage_path=str(storage_path),
        uploaded_by_user_id=current_user.id,
        source=PROFILE_PHOTO_SOURCE,
    )
    db.add(document)
    db.flush()

    profile, _ = _get_or_init_profile(db=db, user=current_user)
    now = datetime.now(timezone.utc)
    profile.profile_photo_url = _profile_photo_url(current_user.id, now)
    profile.updated_at = now
    db.add(profile)

    _delete_profile_photo_files(db, current_user.id, keep_id=document.id)

    db.commit()
    db.refresh(profile)
    db.refresh(document)

    log_activity(
        db=db,
        entity_type="Document",
        entity_id=str(document.id),
        action_type="UPLOAD",
        performed_by_user_id=str(current_user.id),
        old_value=None,
        new_value={
            "original_filename": document.original_filename,
            "file_size_bytes": document.file_size_bytes,
            "mime_type": document.mime_type,
            "source": PROFILE_PHOTO_SOURCE,
        },
    )

    return _profile_to_response(user=current_user, profile=profile)


@router.get("/{user_id}/photo")
def get_profile_photo(
    user_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Serve a colleague's profile photo to any signed-in staff member.

    The browser cannot attach the JWT to an <img> tag, so the frontend loads
    this endpoint with Authorization and displays a blob URL. The file is
    returned inline so it can be shown as an image.
    """
    _ = current_user
    target = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile photo not found")

    document = _latest_profile_photo(db, user_id)
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile photo not found")

    path = _safe_storage_path(document.storage_path)
    if path is None or not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile photo not found")

    media_type = document.mime_type if document.mime_type in _ALLOWED_IMAGE_TYPES else "application/octet-stream"
    return FileResponse(
        path=str(path),
        media_type=media_type,
        filename=document.original_filename,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, max-age=300"},
    )
