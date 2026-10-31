"""Job workers. One pool per kind, never one shared pool.

The "one pool per concern" rule is acharya-ai's, and its ``omr/worker.py`` gives
the reason in two sentences worth keeping:

    "Nothing about OMR may be able to slow, block or fail a paper generation. A
    shared pool is a shared failure domain."

Here the concerns are case extraction, the exhibit vision pass, evaluation and
the retention sweep. A 60-page vision pass must not be able to delay the
evaluation a teacher is waiting on, and neither must be able to stop retention
deleting a case whose licence window has closed.

Started only from ``main.py``'s ``__main__`` block, so importing ``create_app``
in a test or a script never spawns a thread.
"""
from __future__ import annotations

import atexit
import os
import socket
import threading

from server import config
from server.jobs import queue as q
from server.jobs.registry import handler_for, registered_kinds
from server.logger import get_logger

logger = get_logger("job_worker")

_threads: list[threading.Thread] = []
_stop = threading.Event()


def worker_id(kind: str, index: int) -> str:
    """Who holds a claim. Carries host and pid so an abandoned job's row says
    which process died."""
    return f"{socket.gethostname()}:{os.getpid()}:{kind}:{index}"


def _run_one(app, kind: str, wid: str) -> bool:
    """Claim and run a single job. Returns whether there was one to run."""
    with app.app_context():
        handle = q.claim_next(kind, wid)
        if handle is None:
            return False
        fn = handler_for(kind)
        if fn is None:
            q.fail(handle, f"no handler registered for job kind {kind!r}")
            return True
        try:
            result = fn(handle)
            q.complete(handle, result if isinstance(result, dict) else None)
        except Exception as exc:  # noqa: BLE001 - one bad job must not kill the worker
            logger.exception("job handler raised", job_id=handle.id, kind=kind)
            q.fail(handle, f"{type(exc).__name__}: {exc}")
        return True


def _loop(app, kind: str, index: int) -> None:
    wid = worker_id(kind, index)
    poll = config.job_poll_seconds()
    logger.info("worker started", kind=kind, worker=wid, poll_seconds=poll)
    while not _stop.is_set():
        try:
            # Drain before sleeping, so a burst of queued work is not paced at
            # one job per poll interval.
            while not _stop.is_set() and _run_one(app, kind, wid):
                pass
        except Exception:  # noqa: BLE001 - a DB blip must not end the worker
            logger.exception("worker loop error", kind=kind, worker=wid)
        _stop.wait(poll)
    logger.info("worker stopped", kind=kind, worker=wid)


def _reaper_loop(app) -> None:
    """Returns abandoned jobs to the queue.

    Its own thread, and the one piece of this machinery whose absence is
    invisible: without it a job killed by a deploy stays in ``processing``
    forever and nobody finds out.
    """
    interval = max(config.job_heartbeat_stale_seconds() // 2, 30)
    logger.info("reaper started", interval_seconds=interval)
    while not _stop.is_set():
        _stop.wait(interval)
        if _stop.is_set():
            break
        try:
            with app.app_context():
                n = q.reap_stale()
                if n:
                    logger.warning("reaped abandoned jobs", count=n)
        except Exception:  # noqa: BLE001
            logger.exception("reaper error")


def start_workers(app) -> None:
    """Start one pool per registered job kind, plus the reaper."""
    if not config.job_worker_enabled():
        logger.info("job workers disabled by configuration")
        return
    kinds = registered_kinds()
    if not kinds:
        logger.warning("no job handlers are registered; starting the reaper only")

    for kind in kinds:
        for i in range(config.job_worker_count(kind)):
            t = threading.Thread(target=_loop, args=(app, kind, i),
                                 name=f"job-{kind}-{i}", daemon=True)
            t.start()
            _threads.append(t)

    t = threading.Thread(target=_reaper_loop, args=(app,), name="job-reaper", daemon=True)
    t.start()
    _threads.append(t)
    logger.info("job workers running", kinds=list(kinds), threads=len(_threads))


def stop_workers() -> None:
    _stop.set()


atexit.register(stop_workers)
