"""User growth profile & persona discovery endpoints."""
from flask import Blueprint, g, request
from extensions.ext_database import db
from models.persona import Persona
from models.profile import UserProfile
from seed import seed_default_personas
from .common import fail, login_required, ok, parse_uuid


bp = Blueprint("profile", __name__, url_prefix="/api/v1")

VALID_RELATION_STYLES = ("senior_sister", "junior_sister")
VALID_COMM_PREFS = ("listen_first", "balanced", "gentle_direct")


def _clean_str_list(raw, max_items: int = 12, max_len: int = 60) -> list[str]:
    if not isinstance(raw, list):
        return []
    result = []
    for item in raw[:max_items]:
        text = str(item or "").strip()[:max_len]
        if text:
            result.append(text)
    return result


@bp.route("/personas", methods=["GET"])
@login_required
def list_personas():
    seed_default_personas()
    personas = Persona.query.filter_by(is_active=True).order_by(Persona.created_at.asc()).all()
    return ok({"personas": [p.to_dict() for p in personas]})


@bp.route("/profile", methods=["GET"])
@login_required
def get_profile():
    profile = db.session.get(UserProfile, g.current_user.id)
    if profile is None:
        default_persona = seed_default_personas()
        profile = UserProfile(
            user_id=g.current_user.id,
            persona_id=default_persona.id,
            preferred_name=g.current_user.nickname,
        )
        db.session.add(profile)
        db.session.commit()
    return ok({"profile": profile.to_dict()})


@bp.route("/profile", methods=["PATCH"])
@login_required
def update_profile():
    payload = request.get_json(silent=True) or {}
    profile = db.session.get(UserProfile, g.current_user.id)
    if profile is None:
        default_persona = seed_default_personas()
        profile = UserProfile(
            user_id=g.current_user.id,
            persona_id=default_persona.id,
            preferred_name=g.current_user.nickname,
        )
        db.session.add(profile)

    if "preferred_name" in payload:
        name = str(payload.get("preferred_name") or "").strip()[:64]
        if not name:
            return fail("INVALID_NAME", "称呼不能为空。", 400)
        profile.preferred_name = name

    if "life_stage" in payload:
        stage = str(payload.get("life_stage") or "").strip()[:64]
        if stage:
            profile.life_stage = stage

    if "relation_style" in payload:
        style = str(payload.get("relation_style") or "").strip()
        if style not in VALID_RELATION_STYLES:
            return fail("INVALID_RELATION_STYLE", "不支持的相处风格选项。", 400)
        profile.relation_style = style

    if "comm_preference" in payload:
        pref = str(payload.get("comm_preference") or "").strip()
        if pref not in VALID_COMM_PREFS:
            return fail("INVALID_COMM_PREFERENCE", "不支持的沟通偏好选项。", 400)
        profile.comm_preference = pref

    if "onboarding_completed" in payload:
        profile.onboarding_completed = bool(payload.get("onboarding_completed"))

    if "persona_id" in payload:
        pid = parse_uuid(payload.get("persona_id"))
        if pid is None:
            return fail("INVALID_PERSONA_ID", "角色 ID 格式无效。", 400)
        persona = Persona.query.filter_by(id=pid, is_active=True).first()
        if persona is None:
            return fail("PERSONA_NOT_FOUND", "所选角色不存在或未启用。", 404)
        profile.persona_id = persona.id

    if "core_topics" in payload:
        profile.core_topics = _clean_str_list(payload.get("core_topics"))
    if "key_people" in payload:
        profile.key_people = _clean_str_list(payload.get("key_people"))
    if "goals" in payload:
        profile.goals = _clean_str_list(payload.get("goals"))

    db.session.commit()
    return ok({"profile": profile.to_dict()})
