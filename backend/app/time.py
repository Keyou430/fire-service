from datetime import datetime, timezone, timedelta
import time

SHANGHAI = timezone(timedelta(hours=8))


def now():
    return int(time.time())


def iso(value):
    return datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None


def business_date(value=None):
    return datetime.fromtimestamp(now() if value is None else value, SHANGHAI).date().isoformat()
