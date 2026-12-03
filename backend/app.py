"""Flask application factory and CLI commands for Youning."""
import os
import time
import click
from flask import Flask
from sqlalchemy import text
from config import load_app_config
from extensions.ext_celery import init_celery
from extensions.ext_database import db
from extensions.ext_migrate import migrate
from extensions.ext_redis import redis_ext
import models  # noqa: F401  Ensure Alembic discovers all models.
from seed import seed_default_personas


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)

    testing = bool(test_config and test_config.get("TESTING"))
    cfg = load_app_config(testing=testing)
    if test_config:
        cfg.update(test_config)
    app.config.update(cfg)

    os.environ["TZ"] = app.config.get("TIMEZONE", "Asia/Shanghai")
    if hasattr(time, "tzset") and os.name != "nt":
        time.tzset()

    db.init_app(app)
    migrate.init_app(app, db)
    redis_ext.init_app(app)
    init_celery(app)

    _register_blueprints(app)
    _register_commands(app)

    return app


def _register_blueprints(app: Flask) -> None:
    from api.auth import bp as auth_bp
    from api.conversations import bp as conv_bp
    from api.health import bp as health_bp
    from api.memories import bp as memory_bp
    from api.profile import bp as profile_bp

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(profile_bp)
    app.register_blueprint(conv_bp)
    app.register_blueprint(memory_bp)


def _register_commands(app: Flask) -> None:
    @app.cli.command("init-pgvector")
    def init_pgvector_cmd():
        """Ensure pgvector extension is enabled in PostgreSQL."""
        db.session.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        db.session.commit()
        click.echo("pgvector extension is ready.")

    @app.cli.command("seed-personas")
    def seed_personas_cmd():
        """Seed or sync the flagship Youning persona idempotently."""
        persona = seed_default_personas(sync_existing=True)
        click.echo(f"Seeded persona: {persona.slug} ({persona.name})")

    @app.cli.command("seed-knowledge-cards")
    def seed_knowledge_cards_cmd():
        """Seed or sync psychology & growth strategy cards and embed missing vectors."""
        from agent.llm_client import LLMClient
        from knowledge_seed import seed_knowledge_cards

        llm_client = LLMClient.from_app_config(app.config)
        stats = seed_knowledge_cards(llm_client=llm_client, embed_missing=True)
        click.echo(
            f"Knowledge cards synced: total={stats['total']}, created={stats['created']}, "
            f"updated={stats['updated']}, embedded={stats['embedded']}"
        )

    @app.cli.command("backfill-memory-embeddings")
    def backfill_memory_embeddings_cmd():
        """Generate 1024-d embeddings for existing non-deleted memories missing vectors."""
        from agent.llm_client import LLMClient
        from agent.memory import safe_embed_text
        from models.memory import UserMemory

        llm_client = LLMClient.from_app_config(app.config)
        pending = (
            UserMemory.query.filter_by(is_deleted=False)
            .filter(UserMemory.embedding.is_(None))
            .order_by(UserMemory.created_at.asc())
            .all()
        )
        updated = 0
        failed = 0
        for mem in pending:
            vec = safe_embed_text(llm_client, mem.content)
            if vec is not None:
                mem.embedding = vec
                updated += 1
            else:
                failed += 1
        if updated:
            db.session.commit()
        click.echo(
            f"Backfill complete: total={len(pending)}, updated={updated}, skipped_or_failed={failed}"
        )

    @app.cli.command("rebuild-memory-graph")
    @click.option("--user-email", default="", help="Optional: rebuild graph only for one user email.")
    def rebuild_memory_graph_cmd(user_email: str):
        """Idempotently rebuild the Neo4j personal growth graph from PostgreSQL user_memories."""
        from agent.graph_memory import sync_memory_to_graph
        from agent.graph_store import get_graph_store
        from agent.llm_client import LLMClient
        from models.memory import UserMemory
        from models.user import User

        store = get_graph_store()
        if not store.enabled:
            click.echo("Neo4j is disabled (NEO4J_ENABLED=false or missing NEO4J_PASSWORD).")
            return
        if not store.ping():
            click.echo("Neo4j is unreachable. Please ensure youning-neo4j container is running.")
            return

        store.ensure_schema()
        llm_client = LLMClient.from_app_config(app.config)

        user_query = User.query
        if user_email.strip():
            user_query = user_query.filter_by(email=user_email.strip().lower())
        users = user_query.all()

        total_memories = 0
        total_triples = 0
        for u in users:
            store.clear_user_graph(u.id)
            mems = (
                UserMemory.query.filter_by(user_id=u.id, is_deleted=False)
                .order_by(UserMemory.created_at.asc())
                .all()
            )
            for mem in mems:
                total_memories += 1
                total_triples += sync_memory_to_graph(
                    user_id=u.id,
                    memory_id=mem.id,
                    content=mem.content,
                    emotion_tag=mem.emotion_tag,
                    memory_type=mem.memory_type,
                    llm_client=llm_client,
                    graph_store=store,
                    replace_existing=False,
                )

        click.echo(
            f"Memory graph rebuilt: users={len(users)}, memories={total_memories}, triples_written={total_triples}"
        )


def _build_default_app():
    if os.environ.get("YOUNING_SKIP_DEFAULT_APP") == "1":
        return None
    return create_app()


app = _build_default_app()
celery = app.extensions["celery"] if app is not None else None


if __name__ == "__main__":
    if app is None:
        app = create_app()
    app.run(
        debug=app.config.get("DEBUG", False),
        host=app.config.get("BACKEND_HOST", "127.0.0.1"),
        port=app.config.get("BACKEND_PORT", 5050),
    )
