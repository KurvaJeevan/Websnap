"""All tables from the approved schema. Portable SQL only (SQLite now, PostgreSQL later)."""
from datetime import datetime

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base, new_id, utcnow


def pk():
    return mapped_column(String(36), primary_key=True, default=new_id)


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(30), unique=True)


class Permission(Base):
    __tablename__ = "permissions"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(80), unique=True)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id"), primary_key=True)
    permission_id: Mapped[str] = mapped_column(ForeignKey("permissions.id"), primary_key=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")  # invited|active|disabled
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    invite_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    invite_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    totp_secret: Mapped[str | None] = mapped_column(String(255))  # reserved for 2FA milestone
    last_login: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    role: Mapped[Role] = relationship()
    profile: Mapped["PhotographerProfile | None"] = relationship(back_populates="user", uselist=False)


class PhotographerProfile(Base):
    __tablename__ = "photographer_profiles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(30))
    studio_name: Mapped[str | None] = mapped_column(String(120))
    logo_asset_id: Mapped[str | None] = mapped_column(String(100))
    approval_status: Mapped[str] = mapped_column(String(20), default="approved")
    user: Mapped[User] = relationship(back_populates="profile")


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = pk()
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    user: Mapped[User] = relationship()


class Wedding(Base):
    __tablename__ = "weddings"
    id: Mapped[str] = pk()
    sequence_no: Mapped[int] = mapped_column(Integer, unique=True)
    folder_name: Mapped[str] = mapped_column(String(60))  # e.g. Wedding_001 (Drive folder, created in Milestone 3)
    name: Mapped[str] = mapped_column(String(200))
    welcome_message: Mapped[str | None] = mapped_column(String(500))
    bride: Mapped[str | None] = mapped_column(String(120))
    groom: Mapped[str | None] = mapped_column(String(120))
    wedding_date: Mapped[datetime | None] = mapped_column(DateTime)
    venue: Mapped[str | None] = mapped_column(String(200))
    cover_asset_id: Mapped[str | None] = mapped_column(String(100))
    show_studio_logo: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|inactive|closed|suspended
    drive_root_folder_id: Mapped[str | None] = mapped_column(String(100))
    drive_originals_folder_id: Mapped[str | None] = mapped_column(String(100))
    drive_thumbnails_folder_id: Mapped[str | None] = mapped_column(String(100))
    drive_assets_folder_id: Mapped[str | None] = mapped_column(String(100))
    guest_access_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_original_download: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    allow_guest_browse_all: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    retention_days: Mapped[int] = mapped_column(Integer, default=90)
    match_threshold: Mapped[float | None] = mapped_column(Float)  # per-event override
    biometrics_purged_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class WeddingPhotographer(Base):
    __tablename__ = "wedding_photographers"
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), default="owner")


class Photo(Base):
    __tablename__ = "photos"
    id: Mapped[str] = pk()
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"))
    content_hash: Mapped[str] = mapped_column(String(64))
    drive_file_id: Mapped[str | None] = mapped_column(String(100))
    filename: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # legacy synced status: pending|uploaded|processed|failed
    upload_status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")  # pending|uploading|uploaded|failed
    processing_status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")  # pending|thumbnail_processing|face_processing|completed|failed
    guest_status: Mapped[str] = mapped_column(String(20), default="waiting", server_default="waiting")  # waiting|ready|hidden
    thumbnail_file_id: Mapped[str | None] = mapped_column(String(100))
    preview_file_id: Mapped[str | None] = mapped_column(String(100))
    storage_backend: Mapped[str] = mapped_column(String(20), default="local", server_default="local")  # drive|local
    local_path: Mapped[str | None] = mapped_column(String(500))
    faces_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    taken_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime)
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        UniqueConstraint("wedding_id", "content_hash"),
        Index("ix_photos_wedding_status", "wedding_id", "status"),
        Index("ix_photos_wedding_guest_status", "wedding_id", "guest_status"),
    )


class FaceEmbedding(Base):
    __tablename__ = "face_embeddings"
    id: Mapped[str] = pk()
    photo_id: Mapped[str] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"))
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"), index=True)
    bbox: Mapped[str | None] = mapped_column(String(100))
    quality: Mapped[float | None] = mapped_column(Float)
    embedding: Mapped[bytes] = mapped_column(LargeBinary)  # encrypted in Milestone 4
    model_version: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)


class GuestSearchSession(Base):
    __tablename__ = "guest_search_sessions"
    id: Mapped[str] = pk()
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"), index=True)
    consent_version: Mapped[str] = mapped_column(String(20))
    consent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    result_count: Mapped[int | None] = mapped_column(Integer)  # no selfie is ever stored


class QRAccessToken(Base):
    __tablename__ = "qr_access_tokens"
    id: Mapped[str] = pk()
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(20), default="selfie", server_default="selfie")  # selfie|gallery
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)


class ProcessorToken(Base):
    """Scoped token letting one remote laptop processor upload & index for ONE wedding only."""
    __tablename__ = "processor_tokens"
    id: Mapped[str] = pk()
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(80), default="Laptop processor")
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)


class UploadJob(Base):
    __tablename__ = "upload_jobs"
    id: Mapped[str] = pk()
    photo_id: Mapped[str] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"))
    state: Mapped[str] = mapped_column(String(20), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    worker_id: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        Index("ix_upload_jobs_state_retry", "state", "next_retry_at"),
        Index("ix_upload_jobs_state_lease", "state", "locked_until"),
    )


class ProcessingJob(Base):
    __tablename__ = "processing_jobs"
    id: Mapped[str] = pk()
    photo_id: Mapped[str] = mapped_column(ForeignKey("photos.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(30))
    state: Mapped[str] = mapped_column(String(20), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    worker_id: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (
        Index("ix_proc_jobs_state", "state"),
        Index("ix_proc_jobs_state_lease", "state", "locked_until"),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = pk()
    actor_id: Mapped[str | None] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    target_type: Mapped[str | None] = mapped_column(String(40))
    target_id: Mapped[str | None] = mapped_column(String(64))
    reason: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class SupportAccessGrant(Base):
    __tablename__ = "support_access_grants"
    id: Mapped[str] = pk()
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"))
    grantee_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    granted_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)


class SystemSetting(Base):
    __tablename__ = "system_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by: Mapped[str | None] = mapped_column(String(36))


class GuestEvent(Base):
    """Anonymous usage counters (no identity, no selfie, no results)."""
    __tablename__ = "guest_events"
    id: Mapped[str] = pk()
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # view|search|download
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GuestRequest(Base):
    """A guest asking the photographer to remove photos or face data."""
    __tablename__ = "guest_requests"
    id: Mapped[str] = pk()
    wedding_id: Mapped[str] = mapped_column(ForeignKey("weddings.id"), index=True)
    message: Mapped[str] = mapped_column(String(500))
    contact: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
