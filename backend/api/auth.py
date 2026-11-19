"""Authentication endpoints: register, login, logout, current user."""
import re
from flask import Blueprint, request, session
from extensions.ext_database import db
from models.profile import UserProfile
from models.user import User
from seed import seed_default_personas
from .common import fail, get_current_user, ok


bp = Blueprint("auth", __name__, url_prefix="/api/v1/auth")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@bp.route("/register", methods=["POST"])
def register():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    nickname = str(payload.get("nickname") or "").strip()

    if not EMAIL_RE.match(email) or len(email) > 255:
        return fail("INVALID_EMAIL", "请输入有效的邮箱地址。", 400)
    if len(password) < 6 or len(password) > 128:
        return fail("INVALID_PASSWORD", "密码长度需在 6 到 128 位之间。", 400)
    if not nickname:
        nickname = email.split("@", 1)[0][:32]
    if len(nickname) > 64:
        return fail("INVALID_NICKNAME", "昵称不能超过 64 个字。", 400)

    if User.query.filter_by(email=email).first() is not None:
        return fail("EMAIL_EXISTS", "这个邮箱已经注册过啦，可以直接登录。", 409)

    default_persona = seed_default_personas()

    user = User(email=email, nickname=nickname)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    profile = UserProfile(
        user_id=user.id,
        persona_id=default_persona.id,
        preferred_name=nickname,
        life_stage="大学生",
        relation_style="senior_sister",
        comm_preference="balanced",
        onboarding_completed=False,
        core_topics=[],
        key_people=[],
        goals=[],
    )
    db.session.add(profile)
    db.session.commit()

    session.permanent = True
    session["user_id"] = str(user.id)

    return ok({"user": user.to_dict(), "profile": profile.to_dict()}, 201)


@bp.route("/login", methods=["POST"])
def login():
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")

    user = User.query.filter_by(email=email).first()
    if user is None or not user.verify_password(password):
        return fail("INVALID_CREDENTIALS", "邮箱或密码不对，再检查一下吧。", 401)
    if not user.is_active:
        return fail("ACCOUNT_DISABLED", "该账号暂不可用。", 403)

    profile = db.session.get(UserProfile, user.id)
    if profile is None:
        default_persona = seed_default_personas()
        profile = UserProfile(
            user_id=user.id,
            persona_id=default_persona.id,
            preferred_name=user.nickname,
        )
        db.session.add(profile)
        db.session.commit()

    session.permanent = True
    session["user_id"] = str(user.id)

    return ok({"user": user.to_dict(), "profile": profile.to_dict()})


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return ok({"logged_out": True})


@bp.route("/me", methods=["GET"])
def me():
    user = get_current_user()
    if user is None:
        return fail("UNAUTHORIZED", "未登录", 401)
    profile = db.session.get(UserProfile, user.id)
    if profile is None:
        default_persona = seed_default_personas()
        profile = UserProfile(
            user_id=user.id,
            persona_id=default_persona.id,
            preferred_name=user.nickname,
        )
        db.session.add(profile)
        db.session.commit()
    return ok({"user": user.to_dict(), "profile": profile.to_dict()})
