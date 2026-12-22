from fastapi import Request
from sqlalchemy.orm import Session

from app.db.models import AuditLog


def audit(db: Session, action: str, actor_id: str | None = None, target_type: str | None = None,
          target_id: str | None = None, reason: str | None = None, request: Request | None = None):
    """Append-only. There is deliberately no update/delete helper."""
    ip = request.client.host if request and request.client else None
    db.add(AuditLog(actor_id=actor_id, action=action, target_type=target_type,
                    target_id=target_id, reason=reason, ip=ip))
    db.commit()
