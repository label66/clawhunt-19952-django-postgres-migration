"""Settings for the legacy billing project.

DATABASE_URL examples:
  postgresql://user:pass@host:5432/dbname          (preferred)
  postgresql://postgres:@/postgres?host=/tmp/pgsock (unix socket)
  sqlite:///tmp/billing.sqlite3                     (local fallback)
Unset DATABASE_URL falls back to a local SQLite file so the baseline
runs anywhere; PostgreSQL is the production / verification target.
"""
import os
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-not-a-secret")
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = ["*"]
INSTALLED_APPS = ["billing"]
MIDDLEWARE = ["django.middleware.common.CommonMiddleware"]
ROOT_URLCONF = "config.urls"
USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


def _database_from_url(url):
    parsed = urlparse(url)
    if parsed.scheme in ("postgres", "postgresql"):
        query = parse_qs(parsed.query)
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")) or "postgres",
            "USER": unquote(parsed.username or "postgres"),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": query.get("host", [parsed.hostname or "localhost"])[0],
            "PORT": str(parsed.port or 5432),
        }
    if parsed.scheme == "sqlite":
        name = unquote(parsed.path)
        if name.startswith("/") and not url.startswith("sqlite:////"):
            name = name[1:]
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": name or ":memory:"}
    raise ValueError(f"Unsupported DATABASE_URL scheme: {parsed.scheme!r}")


_url = os.environ.get("DATABASE_URL", "").strip()
DATABASES = {"default": _database_from_url(_url) if _url else {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": str(BASE_DIR / "db.sqlite3"),
}}
