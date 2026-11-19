"""Export all ORM models so Alembic discovers them automatically."""
from .user import User
from .persona import Persona
from .profile import UserProfile
from .conversation import Conversation
from .message import Message
from .memory import UserMemory, MEMORY_TYPES
from .knowledge import KnowledgeCard

ALL_MODELS = (
    User,
    Persona,
    UserProfile,
    Conversation,
    Message,
    UserMemory,
    KnowledgeCard,
)

__all__ = [
    "User",
    "Persona",
    "UserProfile",
    "Conversation",
    "Message",
    "UserMemory",
    "MEMORY_TYPES",
    "KnowledgeCard",
    "ALL_MODELS",
]
