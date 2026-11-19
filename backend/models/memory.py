"""Long-term episodic memory model backed by PostgreSQL + pgvector."""
from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Index
from sqlalchemy.dialects.postgresql import UUID
from config import EMBEDDING_DIM
from extensions.ext_database import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin, utcnow


MEMORY_TYPES = ("event", "fact", "preference", "relationship", "milestone")


class UserMemory(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "user_memories"

    user_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    memory_type = db.Column(db.String(24), nullable=False, default="event")
    content = db.Column(db.Text, nullable=False)
    emotion_tag = db.Column(db.String(64), nullable=False, default="")
    importance = db.Column(db.Float, nullable=False, default=0.6)
    happened_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    source_message_id = db.Column(
        UUID(as_uuid=True),
        db.ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    embedding = db.Column(Vector(EMBEDDING_DIM), nullable=True)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, server_default="false")

    __table_args__ = (
        CheckConstraint(
            "memory_type IN ('event', 'fact', 'preference', 'relationship', 'milestone')",
            name="ck_user_memories_type",
        ),
        CheckConstraint(
            "importance >= 0.0 AND importance <= 1.0",
            name="ck_user_memories_importance",
        ),
        Index(
            "ix_user_memories_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "memory_type": self.memory_type,
            "content": self.content,
            "emotion_tag": self.emotion_tag,
            "importance": self.importance,
            "happened_at": self.happened_at.isoformat() if self.happened_at else None,
            "source_message_id": (
                str(self.source_message_id) if self.source_message_id else None
            ),
            "has_embedding": self.embedding is not None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
