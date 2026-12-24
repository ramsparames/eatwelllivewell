"""Preview-only programme clock. Never changes the system clock."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import os
from zoneinfo import ZoneInfo

# The production branch must never opt into a simulated programme date.
LIVE_BRANCHES = {"main", "backend", "master"}


def test_mode_enabled(environ=None):
    env = os.environ if environ is None else environ
    database = env.get("DATABASE_URL", "")
    confirmed = env.get("FOUNDATIONS_TEST_DATABASE_URL", "")
    return (
        env.get("FOUNDATIONS_TEST_MODE") == "1"
        and bool(database)
        and database == confirmed
        and env.get("RENDER_GIT_BRANCH", "").lower() not in LIVE_BRANCHES
        and env.get("APP_ENV", "").lower() not in {"production", "prod"}
    )



def require_safe_preview_database(environ=None):
    """Stop a Render branch preview before touching any unconfirmed database."""
    env = os.environ if environ is None else environ
    branch = env.get("RENDER_GIT_BRANCH", "").lower()
    if branch and branch not in LIVE_BRANCHES and not test_mode_enabled(env):
        raise RuntimeError("Render preview requires the explicitly isolated Foundations test database and test mode.")


def real_today():
    return datetime.now(ZoneInfo("Asia/Kolkata")).date()


@dataclass(frozen=True)
class ClockState:
    enabled: bool
    actual: date
    simulated: date | None = None

    @property
    def today(self):
        return self.simulated or self.actual


def initialize_test_clock():
    if not test_mode_enabled():
        return
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""CREATE TABLE IF NOT EXISTS foundations_test_clock (
            singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
            simulated_date DATE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")


def clock_state():
    actual = real_today()
    if not test_mode_enabled():
        return ClockState(False, actual)
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT simulated_date FROM foundations_test_clock WHERE singleton=TRUE")
        row = cur.fetchone()
    return ClockState(True, actual, row["simulated_date"] if row else None)


def date_range(start):
    # Pre-launch day, sixteen complete weeks, first post-programme day.
    return start - timedelta(days=1), start + timedelta(weeks=16)


def validate_test_date(value, start):
    if not value:
        raise ValueError("Choose a simulated date.")
    try:
        selected = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Choose a valid date.") from exc
    earliest, latest = date_range(start)
    if not earliest <= selected <= latest:
        raise ValueError(f"Choose a date between {earliest} and {latest}.")
    return selected


def save_test_date(selected):
    if not test_mode_enabled():
        raise PermissionError("Foundations test mode is disabled")
    from app.database import get_connection
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO foundations_test_clock (singleton, simulated_date)
            VALUES (TRUE, %s) ON CONFLICT (singleton)
            DO UPDATE SET simulated_date=EXCLUDED.simulated_date, updated_at=NOW()""",
            (selected,))
