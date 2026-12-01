"""Calendar dates in the application's configured time zone."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import current_app, has_app_context


def app_timezone():
    name = current_app.config.get('APP_TIMEZONE', 'Europe/Minsk') if has_app_context() else 'Europe/Minsk'
    return ZoneInfo(name)


def today():
    return datetime.now(app_timezone()).date()


def local_date(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(app_timezone()).date()
