"""Structured user growth profile & companion preferences."""
from sqlalchemy.dialects.postgresql import JSONB, UUID
from extensions.ext_database import db
from .base import TimestampMixin


class UserProfile(TimestampMixin, db.Model):
    __tablename__ = "user_profiles"

    user_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    persona_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("personas.id"),
        nullable=False,
    )
    preferred_name = db.Column(db.String(64), nullable=False, default="")
    life_stage = db.Column(db.String(64), nullable=False, default="大学生")
    relation_style = db.Column(db.String(32), nullable=False, default="senior_sister")
    comm_preference = db.Column(db.String(32), nullable=False, default="balanced")
    onboarding_completed = db.Column(
        db.Boolean, nullable=False, default=False, server_default="false"
    )
    core_topics = db.Column(JSONB, nullable=False, default=list)
    key_people = db.Column(JSONB, nullable=False, default=list)
    goals = db.Column(JSONB, nullable=False, default=list)

    persona = db.relationship("Persona", lazy="joined")

    def to_dict(self) -> dict:
        return {
            "user_id": str(self.user_id),
            "persona_id": str(self.persona_id),
            "persona_slug": self.persona.slug if self.persona else None,
            "persona_name": self.persona.name if self.persona else None,
            "preferred_name": self.preferred_name,
            "life_stage": self.life_stage,
            "relation_style": self.relation_style,
            "comm_preference": self.comm_preference,
            "onboarding_completed": self.onboarding_completed,
            "core_topics": self.core_topics or [],
            "key_people": self.key_people or [],
            "goals": self.goals or [],
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
