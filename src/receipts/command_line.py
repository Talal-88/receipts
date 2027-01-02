"""What the commands share: the two logins, and problems told in a sentence, not a traceback."""

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from receipts.config import Settings
from receipts.db import make_engine
from receipts.models import Task
from receipts.report import describe_task
from receipts.tasks import TaskRunning


def number(text: str) -> int:
    """For argparse: the number of a row, as high as the database can count."""
    value = int(text)
    if not 1 <= value < 2**63:
        raise ValueError
    return value


@contextmanager
def both_logins(settings: Settings | None = None) -> Iterator[tuple[Engine, Engine]]:
    """The verifier's login and the worker's, in that order."""
    settings = settings or Settings()
    verifier = make_engine(settings.verifier_database_url)
    worker = make_engine(settings.database_url)
    try:
        yield verifier, worker
    except TaskRunning as error:
        sys.exit(f"{error}. Try again in a moment.")
    except OperationalError as error:
        sys.exit(f"The database cannot be used: {error.orig}")
    finally:
        verifier.dispose()
        worker.dispose()


def show_task(verifier: Engine, task_id: int) -> int:
    """Print how a task ended. Returns the exit code, which is 1 if it failed."""
    with Session(verifier) as session:
        task = session.get_one(Task, task_id)
        print(describe_task(session, task))
        return 1 if task.status == "failed" else 0


def start(main: Callable[[], int]) -> None:
    sys.stdout.reconfigure(errors="backslashreplace")  # customers write in any alphabet
    sys.exit(main())
