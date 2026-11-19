"""Chat message model supporting idempotency, streaming state, moods & UI cards."""
from sqlalchemy import CheckConstraint, Index, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from extensions.ext_database import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin


class Message(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "messages"

    conversation_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reply_to_message_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    client_msg_id = db.Column(db.String(64), nullable=True)
    role = db.Column(db.String(16), nullable=False)
    content = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(16), nullable=False, default="completed")
    mode = db.Column(db.String(24), nullable=True)
    mood_tag = db.Column(db.String(32), nullable=True)
    user_emotion = db.Column(db.String(64), nullable=True)
    risk_level = db.Column(db.String(16), nullable=False, default="none")
    ui_payload = db.Column(JSONB, nullable=True)

    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_messages_role"),
        CheckConstraint(
            "status IN ('streaming', 'completed', 'interrupted')",
            name="ck_messages_status",
        ),
        CheckConstraint(
            "risk_level IN ('none', 'watch', 'crisis')",
            name="ck_messages_risk_level",
        ),
        Index(
            "uq_messages_user_client_msg",
            "user_id",
            "client_msg_id",
            unique=True,
            postgresql_where=text("client_msg_id IS NOT NULL"),
        ),
        Index("ix_messages_conv_created", "conversation_id", "created_at"),
    )

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "conversation_id": str(self.conversation_id),
            "reply_to_message_id": (
                str(self.reply_to_message_id) if self.reply_to_message_id else None
            ),
            "client_msg_id": self.client_msg_id,
            "role": self.role,
            "content": self.content,
            "status": self.status,
            "mode": self.mode,
            "mood_tag": self.mood_tag,
            "user_emotion": self.user_emotion,
            "risk_level": self.risk_level,
            "ui_payload": self.ui_payload,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
