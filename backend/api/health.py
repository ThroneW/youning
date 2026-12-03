"""Health check endpoint verifying PostgreSQL, pgvector, Redis, and optional Neo4j."""
from flask import Blueprint
from sqlalchemy import text
from agent.graph_store import get_graph_store
from extensions.ext_database import db
from extensions.ext_redis import redis_ext
from .common import ok


bp = Blueprint("health", __name__, url_prefix="/api/v1")


@bp.route("/health", methods=["GET"])
def health():
    db_ok = False
    pgvector_ok = False
    redis_ok = False

    try:
        db.session.execute(text("SELECT 1"))
        db_ok = True
        ext = db.session.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
        pgvector_ok = ext == "vector"
    except Exception:
        db.session.rollback()

    try:
        redis_ok = redis_ext.ping()
    except Exception:
        redis_ok = False

    neo4j_state = get_graph_store().ping()
    neo4j_status = "disabled" if neo4j_state is None else bool(neo4j_state)

    status = 200 if (db_ok and pgvector_ok) else 503
    return ok(
        {
            "service": "youning-backend",
            "database": db_ok,
            "pgvector": pgvector_ok,
            "redis": redis_ok,
            "neo4j": neo4j_status,
        },
        status=status,
    )
