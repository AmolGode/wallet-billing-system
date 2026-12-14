import time
from datetime import timedelta
from decimal import Decimal

import pytest

from consultations import worker
from consultations.models import Session
from wallet.models import Wallet

from .conftest import BASE, T0


def test_worker_bills_due_minutes_and_ends_broke_sessions(world, clock):
    w = world
    w.fund('250.00')
    sid = w.ready_session()
    clock(0)
    w.uc.post(f'{BASE}{sid}/start/')  # minute 1 paid, 200 left

    clock(130)  # minute 3 begun
    assert worker.bill_active_sessions() == 1
    s = Session.objects.get(pk=sid)
    assert s.billed_minutes == 3 and s.status == 'in_progress'

    assert worker.bill_active_sessions() == 1  # same time again: nothing new charged
    assert Session.objects.get(pk=sid).billed_minutes == 3
    assert Wallet.objects.get(user=w.user).balance == Decimal('100.00')

    clock(400)  # minute 7 due, only 5 are affordable
    worker.bill_active_sessions()
    s = Session.objects.get(pk=sid)
    assert s.status == 'completed' and s.ended_by == 'system: Insufficient Balance'
    assert s.billed_minutes == 5
    assert s.ended_at == T0 + timedelta(minutes=5)
    assert Wallet.objects.get(user=w.user).balance == Decimal('0.00')

    assert worker.bill_active_sessions() == 0  # nothing active any more


def test_worker_thread_starts_once_and_stops(monkeypatch):
    calls = []
    monkeypatch.setattr(worker, 'bill_active_sessions', lambda: calls.append(1) or 0)
    t1 = worker.start_worker(interval=0.02)
    t2 = worker.start_worker(interval=0.02)
    assert t1 is t2 and t1.daemon
    time.sleep(0.2)
    worker.stop_worker()
    assert not t1.is_alive()
    assert len(calls) >= 2
