"""
Background billing worker (one daemon thread per server process).

Every `interval` seconds it bills all in_progress sessions through the same
idempotent billing function the /bill/ endpoint uses. A session whose wallet
cannot cover the next minute is ended by the system inside that function.
Safe to run alongside the endpoint, other workers, or a restart: a minute can
never be charged twice (unique (session, minute_index) + row locks).
"""
import logging
import threading

from django.db import connections

from . import services
from .models import Session, SessionStatus

logger = logging.getLogger(__name__)

_thread = None
_stop = threading.Event()
_lock = threading.Lock()


def bill_active_sessions():
    """One pass over all in_progress sessions. Returns how many were processed."""
    ids = list(
        Session.objects.filter(status=SessionStatus.IN_PROGRESS).values_list('id', flat=True)
    )
    for session_id in ids:
        try:
            services.bill_session_as_system(session_id)
        except Exception:
            # one bad session must not stop billing of the others
            logger.exception('Billing failed for session %s', session_id)
    return len(ids)


def _run(interval):
    logger.info('Billing worker started (interval=%ss)', interval)
    while not _stop.is_set():
        try:
            bill_active_sessions()
        except Exception:
            logger.exception('Billing worker pass failed')
        finally:
            connections.close_all()  # thread owns its own DB connections
        _stop.wait(interval)
    logger.info('Billing worker stopped')


def start_worker(interval=5):
    """Start the daemon thread once per process. Returns the thread."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return _thread
        _stop.clear()
        _thread = threading.Thread(
            target=_run, args=(interval,), name='billing-worker', daemon=True
        )
        _thread.start()
        return _thread


def stop_worker(timeout=5):
    global _thread
    with _lock:
        _stop.set()
        if _thread is not None:
            _thread.join(timeout)
        _thread = None
