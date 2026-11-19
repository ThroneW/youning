"""Shared API helpers and session authentication guard."""
from functools import wraps
from typing import Optional
import uuid
from flask import g, jsonify, session
from extensions.ext_database import db
from models.user import User


def ok(data=None, status: int = 200):
    body = {"ok": True}
    if data is not None:
        body["data"] = data
    return jsonify(body), status


def fail(code: str, message: str, status: int = 400):
    return jsonify({"ok": False, "error": {"code": code, "message": message}}), status


def parse_uuid(value: str) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def get_current_user() -> Optional[User]:
    raw_id = session.get("user_id")
    uid = parse_uuid(raw_id) if raw_id else None
    if uid is None:
        return None
    user = db.session.get(User, uid)
    if user is None or not user.is_active:
        session.pop("user_id", None)
        return None
    return user


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if user is None:
            return fail("UNAUTHORIZED", "请先登录后再继续。", 401)
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper
