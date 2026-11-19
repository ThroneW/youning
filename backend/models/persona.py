"""Pluggable companion persona registry (supports future avatars & voices)."""
from sqlalchemy.dialects.postgresql import JSONB
from extensions.ext_database import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin


class Persona(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "personas"

    slug = db.Column(db.String(64), nullable=False, unique=True, index=True)
    name = db.Column(db.String(64), nullable=False)
    tagline = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    system_prompt = db.Column(db.Text, nullable=False)
    style_presets = db.Column(JSONB, nullable=False, default=dict)
    avatar_states = db.Column(JSONB, nullable=False, default=dict)
    voice_config = db.Column(JSONB, nullable=False, default=dict)
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default="true")

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "slug": self.slug,
            "name": self.name,
            "tagline": self.tagline,
            "description": self.description,
            "style_presets": self.style_presets or {},
            "avatar_states": self.avatar_states or {},
            "voice_config": self.voice_config or {},
            "is_active": self.is_active,
        }
