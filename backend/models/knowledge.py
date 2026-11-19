"""Psychology & growth methodology strategy cards (populated in Milestone 3)."""
from pgvector.sqlalchemy import Vector
from sqlalchemy import Index
from config import EMBEDDING_DIM
from extensions.ext_database import db
from .base import TimestampMixin, UUIDPrimaryKeyMixin


class KnowledgeCard(UUIDPrimaryKeyMixin, TimestampMixin, db.Model):
    __tablename__ = "knowledge_cards"

    category = db.Column(db.String(48), nullable=False, index=True)
    title = db.Column(db.String(120), nullable=False)
    trigger_scenarios = db.Column(db.Text, nullable=False, default="")
    guidance_content = db.Column(db.Text, nullable=False)
    embedding = db.Column(Vector(EMBEDDING_DIM), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        Index(
            "ix_knowledge_cards_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    def to_dict(self) -> dict:
        return {
            "id": str(self.id),
            "category": self.category,
            "title": self.title,
            "trigger_scenarios": self.trigger_scenarios,
            "guidance_content": self.guidance_content,
            "is_active": self.is_active,
        }
