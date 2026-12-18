"""Authentication routes."""
from flask import Blueprint, g, jsonify, request
from backend.auth import create_access_token, require_auth, verify_password
from backend.database import get_session
from backend.models import User

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    db = get_session()
    user = db.query(User).filter(User.username == username, User.active_status.is_(True)).first()
    if not user or not verify_password(password, user.password_hash):
        return jsonify({"error": "Invalid username or password."}), 401

    token = create_access_token(user)
    return jsonify({
        "access_token": token,
        "user": {
            "user_id": user.user_id,
            "username": user.username,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
        },
    })


@auth_bp.get("/me")
@require_auth
def me():
    user: User = g.current_user
    return jsonify({
        "user_id": user.user_id,
        "username": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
    })
