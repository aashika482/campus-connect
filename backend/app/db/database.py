from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

# libpq-style options Neon puts in its URLs that asyncpg rejects (SSL is set via connect_args)
_UNSUPPORTED_PARAMS = {"sslmode", "channel_binding"}


def _make_async_url(url: str) -> str:
    """Point the URL at the asyncpg driver and drop query params asyncpg doesn't accept."""
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k not in _UNSUPPORTED_PARAMS]
    return urlunsplit(parts._replace(query=urlencode(query)))


engine = create_async_engine(
    _make_async_url(settings.DATABASE_URL),
    echo=settings.DEBUG,
    # A page fires ~10 requests at once. Connections beyond pool_size are closed after use, and opening a
    # new one to a cloud database costs several round trips (~1 s), so keep enough warm ones for a page.
    pool_size=15,
    max_overflow=5,
    # Neon suspends the database after 5 minutes without activity, killing its connections; a pooled one
    # handed out after that failed with a 500 ("connection is closed"). Retiring connections after 4 minutes
    # avoids that without pool_pre_ping, which spent an extra round trip (~0.13 s from India) on every request.
    pool_recycle=240,
    connect_args={"ssl": settings.database_ssl},
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
