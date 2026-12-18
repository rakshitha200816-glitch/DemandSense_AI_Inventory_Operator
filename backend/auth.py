"""Authentication, JWT tokens, RBAC decorators, and buyer review token helpers."""
from datetime import datetime, timedelta, timezone
from functools import wraps
import uuid
import jwt
from flask import current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from backend.database import get_session
from backend.models import ApprovalAudit, User


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return check_password_hash(password_hash, password)


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.user_id,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "email": user.email,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(hours=current_app.config["JWT_EXPIRY_HOURS"]),
    }
    return jwt.encode(payload, current_app.config["JWT_SECRET_KEY"], algorithm="HS256")


def create_review_token(po_id: str, version: int) -> tuple[str, str, datetime]:
    """Create a short-lived, single-use review token bound to a specific PO ID and version."""
    now = datetime.now(timezone.utc)
    jti = uuid.uuid4().hex
    expires_at = now + timedelta(hours=current_app.config["REVIEW_TOKEN_EXPIRY_HOURS"])
    payload = {
        "po_id": po_id,
        "version": version,
        "jti": jti,
        "type": "po_review",
        "iat": now,
        "exp": expires_at,
    }
    token = jwt.encode(payload, current_app.config["JWT_SECRET_KEY"], algorithm="HS256")
    return token, jti, expires_at


def decode_token(token: str) -> dict:
    return jwt.decode(token, current_app.config["JWT_SECRET_KEY"], algorithms=["HS256"])


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"error": "Authentication required."}), 401
        token = auth_header[7:].strip()
        try:
            payload = decode_token(token)
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Session token has expired. Please sign in again."}), 401
        except jwt.InvalidTokenError:
            return jsonify({"error": "Invalid authentication token."}), 401

        if payload.get("type") != "access":
            return jsonify({"error": "Invalid token type for API access."}), 401

        db = get_session()
        user = db.query(User).filter(User.user_id == payload["sub"], User.active_status.is_(True)).first()
        if not user:
            return jsonify({"error": "User account not found or inactive."}), 401

        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def require_roles(*allowed_roles: str):
    def decorator(fn):
        @wraps(fn)
        @require_auth
        def wrapper(*args, **kwargs):
            user: User = g.current_user
            if user.role not in allowed_roles:
                # Log unauthorized access attempts on sensitive actions (AC-09)
                db = get_session()
                po_id = kwargs.get("po_id")
                audit = ApprovalAudit(
                    audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
                    po_id=po_id if po_id else None,
                    actor_id=user.username,
                    actor_role=user.role,
                    action="UNAUTHORIZED_ATTEMPT",
                    comment=f"Blocked {request.method} {request.path}; requires roles {list(allowed_roles)}.",
                )
                db.add(audit)
                db.commit()
                return (
                    jsonify(
                        {
                            "error": f"Access denied for role '{user.role}'. Required role: {', '.join(allowed_roles)}."
                        }
                    ),
                    403,
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator
