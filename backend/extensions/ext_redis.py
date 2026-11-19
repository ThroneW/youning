"""Redis client wrapper."""
import redis


class RedisExtension:
    def __init__(self):
        self.client = None

    def init_app(self, app):
        url = app.config.get("REDIS_URL")
        if url:
            self.client = redis.from_url(url, decode_responses=True)
        app.extensions["redis"] = self

    def ping(self) -> bool:
        if self.client is None:
            return False
        return bool(self.client.ping())


redis_ext = RedisExtension()
