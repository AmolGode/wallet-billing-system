import threading
from decimal import Decimal

import pytest
from django.db import connection

from consultations import worker
from consultations.models import BillingEntry, Session
from wallet.models import Wallet

from .conftest import BASE


def _run_parallel(funcs):
    results = [None] * len(funcs)

    def wrap(i, fn):
        try:
            results[i] = fn()
        finally:
            connection.close()

    threads = [threading.Thread(target=wrap, args=(i, f)) for i, f in enumerate(funcs)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


@pytest.mark.django_db(transaction=True)
def test_concurrent_billing_charges_each_minute_once(world, clock):
    w = world
    w.fund('1000')
    sid = w.ready_session()
    clock(0)
    w.uc.post(f'{BASE}{sid}/start/')
    clock(130)  # minutes 1..3 due
    calls = [lambda: w.uc.post(f'{BASE}{sid}/bill/').status_code,
             lambda: w.pc.post(f'{BASE}{sid}/bill/').status_code] * 3
    calls.append(lambda: worker.bill_active_sessions())
    _run_parallel(calls)
    s = Session.objects.get(pk=sid)
    assert s.billed_minutes == 3 and s.total_charged == Decimal('150.00')
    assert BillingEntry.objects.filter(session=s).count() == 3
    assert Wallet.objects.get(user=w.user).balance == Decimal('850.00')


@pytest.mark.django_db(transaction=True)
def test_concurrent_starts_of_two_sessions_allow_only_one(world, clock):
    w = world
    w.fund('1000')
    s1, s2 = w.ready_session(), w.ready_session()
    clock(0)
    codes = _run_parallel([
        lambda: w.uc.post(f'{BASE}{s1}/start/').status_code,
        lambda: w.uc.post(f'{BASE}{s2}/start/').status_code,
    ])
    assert sorted(codes) == [200, 400]  # never a 500
    assert Session.objects.filter(user=w.user, status='in_progress').count() == 1
    assert Wallet.objects.get(user=w.user).balance == Decimal('950.00')


@pytest.mark.django_db(transaction=True)
def test_concurrent_user_and_provider_end_only_one_wins(world, clock):
    w = world
    w.fund('500')
    sid = w.ready_session()
    clock(0)
    w.uc.post(f'{BASE}{sid}/start/')
    clock(30)
    codes = _run_parallel([
        lambda: w.uc.post(f'{BASE}{sid}/end/').status_code,
        lambda: w.pc.post(f'{BASE}{sid}/end/').status_code,
    ])
    assert sorted(codes) == [200, 400]
    s = Session.objects.get(pk=sid)
    assert s.status == 'completed' and s.billed_minutes == 1
    assert s.history.filter(action__startswith='end_').count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_start_of_same_session_charges_once(world, clock):
    w = world
    w.fund('500')
    sid = w.ready_session()
    clock(0)
    codes = _run_parallel([lambda: w.uc.post(f'{BASE}{sid}/start/').status_code] * 4)
    assert sorted(codes) == [200, 400, 400, 400]
    assert Wallet.objects.get(user=w.user).balance == Decimal('450.00')
    assert BillingEntry.objects.filter(session_id=sid).count() == 1
