"""Conversation session model with rolling summary."""
from sqlalchemy.dialects.postgresql import UUID
from extensions.ext_database import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "conversations"

    user_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    persona_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("personas.id"),
        nullable=False,
    )
    title = db.Column(db.String(120), nullable=False, default="新的对话")
    running_summary = db.Column(db.Text, nullable=False, default="")
    summary_upto_message_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey(
            "messages.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_conversations_summary_upto_message_id",
        ),
        nullable=True,
    )
    last_message_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    persona = db.relationship("Persona", lazy="joined")

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "user_id": str(self.user_id),
            "persona_id": str(self.persona_id),
            "persona_name": self.persona.name if self.persona else None,
            "title": self.title,
            "running_summary": self.running_summary,
            "last_message_at": (
                self.last_message_at.isoformat() if self.last_message_at else None
            ),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
