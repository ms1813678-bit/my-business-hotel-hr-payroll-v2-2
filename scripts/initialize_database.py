"""Apply versioned schema migrations from any working directory."""
from pathlib import Path

from alembic import command
from alembic.config import Config


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    # If this process ever stops making progress, it says where it is by itself: a migration that hangs leaves a stack
    # in the log, so nobody has to wait on a runner to learn that it is stuck (16 Dec 2026).
    import faulthandler

    faulthandler.dump_traceback_later(60, repeat=True)
    try:
        config = Config(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
        command.upgrade(config, "head")
    finally:
        faulthandler.cancel_dump_traceback_later()
    print("Database migrations applied successfully.")


if __name__ == "__main__":
    main()
