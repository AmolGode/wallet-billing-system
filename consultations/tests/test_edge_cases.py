from datetime import timedelta
from decimal import Decimal

from rest_framework.test import APIClient

from accounts.models import User
from consultations import worker
from consultations.models import BillingEntry, Session
from wallet.models import InsufficientBalance, Wallet

from .conftest import BASE, T0


def _url(sid, action=''):
    return f'{BASE}{sid}/{action + "/" if action else ""}'


# ---------- invalid state transitions (all must be 400) ----------

def test_cannot_accept_before_assign(world):
    sid = world.uc.post(BASE, {}, format='json').data['id']
    r = world.pc.post(_url(sid, 'accept'))
    # provider is not assigned yet -> not allowed (403) rather than a state error
    assert r.status_code in (400, 403)
    assert Session.objects.get(pk=sid).status == 'unassigned'


def test_cannot_start_before_accept(world):
    w = world
    w.fund('500')
    sid = w.uc.post(BASE, {}, format='json').data['id']
    w.uc.post(_url(sid, 'assign'), {'provider_id': w.provider.id}, format='json')
    r = w.uc.post(_url(sid, 'start'))
    assert r.status_code == 400 and 'assigned' in r.data['detail']


def test_cannot_assign_twice(world):
    w = world
    sid = w.uc.post(BASE, {}, format='json').data['id']
    assert w.uc.post(_url(sid, 'assign'), {'provider_id': w.provider.id}, format='json').status_code == 200
    r = w.uc.post(_url(sid, 'assign'), {'provider_id': w.provider2.id}, format='json')
    assert r.status_code == 400
    assert Session.objects.get(pk=sid).provider_id == w.provider.id


def test_cannot_accept_twice(world):
    w = world
    sid = w.ready_session()
    assert w.pc.post(_url(sid, 'accept')).status_code == 400


def test_cannot_start_twice(world, clock):
    w = world
    w.fund('1000')
    sid = w.ready_session()
    clock(0)
    assert w.uc.post(_url(sid, 'start')).status_code == 200
    r = w.uc.post(_url(sid, 'start'))
    assert r.status_code == 400
    assert Wallet.objects.get(user=w.user).balance == Decimal('950.00')  # not charged again


def test_cannot_end_twice_or_bill_after_end(world, clock):
    w = world
    w.fund('500')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    assert w.uc.post(_url(sid, 'end')).status_code == 200
    assert w.uc.post(_url(sid, 'end')).status_code == 400
    assert w.pc.post(_url(sid, 'end')).status_code == 400
    assert w.uc.post(_url(sid, 'bill')).status_code == 400


def test_cannot_bill_session_that_has_not_started(world):
    w = world
    sid = w.ready_session()
    assert w.uc.post(_url(sid, 'bill')).status_code == 400


def test_user_ending_after_system_ended_it_gets_400(world, clock):
    w = world
    w.fund('250')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(400)
    w.uc.post(_url(sid, 'bill'))  # system ends it
    r = w.uc.post(_url(sid, 'end'))
    assert r.status_code == 400
    assert Session.objects.get(pk=sid).ended_by == 'system: Insufficient Balance'


# ---------- assign validation ----------

def test_assign_rejects_unknown_or_non_provider(world):
    w = world
    sid = w.uc.post(BASE, {}, format='json').data['id']
    assert w.uc.post(_url(sid, 'assign'), {'provider_id': 99999}, format='json').status_code == 400
    assert w.uc.post(_url(sid, 'assign'), {'provider_id': w.user2.id}, format='json').status_code == 400
    assert w.uc.post(_url(sid, 'assign'), {}, format='json').status_code == 400
    assert Session.objects.get(pk=sid).status == 'unassigned'


# ---------- roles and ownership ----------

def test_unauthenticated_is_401(world):
    assert APIClient().post(BASE, {}, format='json').status_code == 401


def test_provider_cannot_create_session(world):
    assert world.pc.post(BASE, {}, format='json').status_code == 403


def test_user_cannot_accept(world):
    w = world
    sid = w.uc.post(BASE, {}, format='json').data['id']
    w.uc.post(_url(sid, 'assign'), {'provider_id': w.provider.id}, format='json')
    assert w.uc.post(_url(sid, 'accept')).status_code == 403


def test_other_provider_cannot_accept(world):
    w = world
    sid = w.uc.post(BASE, {}, format='json').data['id']
    w.uc.post(_url(sid, 'assign'), {'provider_id': w.provider.id}, format='json')
    assert w.pc2.post(_url(sid, 'accept')).status_code == 403
    assert Session.objects.get(pk=sid).status == 'assigned'


def test_other_user_cannot_touch_my_session(world, clock):
    w = world
    w.fund('500')
    sid = w.ready_session()
    for action in ('assign', 'start', 'end', 'bill'):
        body = {'provider_id': w.provider.id} if action == 'assign' else {}
        assert w.uc2.post(_url(sid, action), body, format='json').status_code == 403
    assert Session.objects.get(pk=sid).status == 'accepted_by_provider'


def test_unrelated_provider_cannot_end_or_bill(world, clock):
    w = world
    w.fund('500')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    assert w.pc2.post(_url(sid, 'end')).status_code == 403
    assert w.pc2.post(_url(sid, 'bill')).status_code == 403
    assert Session.objects.get(pk=sid).status == 'in_progress'


def test_detail_and_list_visibility(world):
    w = world
    sid = w.ready_session()
    assert w.uc.get(_url(sid)).status_code == 200
    assert w.pc.get(_url(sid)).status_code == 200
    assert w.uc2.get(_url(sid)).status_code == 403
    assert w.uc.get(_url(99999)).status_code == 404
    assert [s['id'] for s in w.uc.get(BASE).data] == [sid]
    assert w.uc2.get(BASE).data == []


def test_unknown_session_is_404(world):
    assert world.uc.post(_url(99999, 'start')).status_code == 404


# ---------- starting rules ----------

def test_balance_exactly_five_minutes_can_start(world, clock):
    w = world
    w.fund('250.00')
    sid = w.ready_session()
    clock(0)
    assert w.uc.post(_url(sid, 'start')).status_code == 200


def test_zero_balance_cannot_start(world):
    w = world
    sid = w.ready_session()
    r = w.uc.post(_url(sid, 'start'))
    assert r.status_code == 400 and 'Insufficient balance' in r.data['detail']


def test_second_active_session_blocked(world, clock):
    w = world
    w.fund('1000')
    s1, s2 = w.ready_session(), w.ready_session()
    clock(0)
    assert w.uc.post(_url(s1, 'start')).status_code == 200
    r = w.uc.post(_url(s2, 'start'))
    assert r.status_code == 400 and 'in progress' in r.data['detail']
    assert Session.objects.get(pk=s2).status == 'accepted_by_provider'
    assert Wallet.objects.get(user=w.user).balance == Decimal('950.00')


def test_can_start_next_session_after_first_ended(world, clock):
    w = world
    w.fund('1000')
    s1, s2 = w.ready_session(), w.ready_session()
    clock(0)
    w.uc.post(_url(s1, 'start'))
    w.uc.post(_url(s1, 'end'))
    assert w.uc.post(_url(s2, 'start')).status_code == 200


def test_two_users_can_have_active_sessions_at_once(world, clock):
    w = world
    w.fund('500')
    w.fund('500', user=w.user2)
    s1 = w.ready_session()
    s2 = w.ready_session(client=w.uc2, provider=w.provider2)
    clock(0)
    assert w.uc.post(_url(s1, 'start')).status_code == 200
    assert w.uc2.post(_url(s2, 'start')).status_code == 200


# ---------- rate is frozen ----------

def test_rate_is_frozen_when_provider_changes_price(world, clock):
    w = world
    w.fund('1000')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    User.objects.filter(pk=w.provider.pk).update(rate_per_min=Decimal('500.00'))
    clock(130)
    r = w.uc.post(_url(sid, 'bill'))
    assert r.data['rate_per_min'] == '50.00'
    assert r.data['total_charged'] == '150.00' and r.data['wallet_balance'] == '850.00'


# ---------- billing edges ----------

def test_minute_boundary(world, clock):
    w = world
    w.fund('1000')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(59)
    assert w.uc.post(_url(sid, 'bill')).data['billed_minutes'] == 1
    clock(60)  # exactly 1:00 is still minute 1
    assert w.uc.post(_url(sid, 'bill')).data['billed_minutes'] == 1
    clock(61)  # 1:01 has entered minute 2
    assert w.uc.post(_url(sid, 'bill')).data['billed_minutes'] == 2
    clock(120)
    assert w.uc.post(_url(sid, 'bill')).data['billed_minutes'] == 2
    clock(121)
    assert w.uc.post(_url(sid, 'bill')).data['billed_minutes'] == 3


def test_ending_immediately_still_pays_first_minute(world, clock):
    w = world
    w.fund('500')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    r = w.uc.post(_url(sid, 'end'))
    assert r.data['billed_minutes'] == 1 and r.data['wallet_balance'] == '450.00'


def test_late_billing_catches_up_all_missed_minutes(world, clock):
    w = world
    w.fund('1000')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(10 * 60 + 5)  # nobody billed for 10 minutes
    r = w.uc.post(_url(sid, 'bill'))
    assert r.data['billed_minutes'] == 11 and r.data['charged_now'] == '500.00'
    assert list(BillingEntry.objects.filter(session_id=sid).values_list('minute_index', flat=True)) == list(range(1, 12))


def test_late_billing_partially_paid_then_system_ends(world, clock):
    w = world
    w.fund('300.00')  # 6 minutes affordable
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(3600)  # a whole hour passed unbilled
    r = w.uc.post(_url(sid, 'bill'))
    assert r.data['status'] == 'completed'
    assert r.data['billed_minutes'] == 6 and r.data['total_charged'] == '300.00'
    assert r.data['wallet_balance'] == '0.00'
    assert Session.objects.get(pk=sid).ended_at == T0 + timedelta(minutes=6)


def test_user_ending_when_balance_ran_out_is_system_ended_not_user(world, clock):
    w = world
    w.fund('250.00')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(301)  # minute 6 due (past 5:00), wallet empty, provider ends at the same moment
    r = w.pc.post(_url(sid, 'end'))
    assert r.status_code == 200
    assert r.data['status'] == 'completed' and r.data['ended_by'] == 'system: Insufficient Balance'
    assert r.data['wallet_balance'] == '0.00'


def test_fractional_rate(world, clock):
    w = world
    User.objects.filter(pk=w.provider.pk).update(rate_per_min=Decimal('33.33'))
    w.fund('200.00')  # needs 166.65
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(125)
    r = w.uc.post(_url(sid, 'bill'))
    assert r.data['billed_minutes'] == 3 and r.data['total_charged'] == '99.99'
    assert r.data['wallet_balance'] == '100.01'


def test_wallet_debit_never_goes_negative(world):
    w = world
    wallet = Wallet.objects.get(user=w.user)
    wallet.balance = Decimal('40.00')
    wallet.save()
    try:
        wallet.debit(Decimal('50.00'))
        raised = False
    except InsufficientBalance:
        raised = True
    assert raised
    assert Wallet.objects.get(user=w.user).balance == Decimal('40.00')


def test_history_records_system_end(world, clock):
    w = world
    w.fund('250.00')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(400)
    w.uc.post(_url(sid, 'bill'))
    last = w.uc.get(_url(sid)).data['history'][-1]
    assert last['action'] == 'end_system' and last['actor'] is None
    assert last['reason'] == 'Insufficient Balance'


# ---------- worker robustness ----------

def test_worker_continues_after_one_session_fails(world, clock, monkeypatch):
    w = world
    w.fund('500')
    w.fund('500', user=w.user2)
    s1 = w.ready_session()
    s2 = w.ready_session(client=w.uc2, provider=w.provider2)
    clock(0)
    w.uc.post(_url(s1, 'start'))
    w.uc2.post(_url(s2, 'start'))
    clock(70)

    from consultations import services
    real = services.bill_session_as_system

    def flaky(session_id):
        if session_id == s1:
            raise RuntimeError('boom')
        return real(session_id)

    monkeypatch.setattr(services, 'bill_session_as_system', flaky)
    assert worker.bill_active_sessions() == 2
    assert Session.objects.get(pk=s1).billed_minutes == 1  # failed one untouched
    assert Session.objects.get(pk=s2).billed_minutes == 2  # the other was still billed


def test_exact_three_minutes_costs_three_minutes(world, clock):
    """Spec example: rate 50, session of exactly 3 minutes = 150 (not 200)."""
    w = world
    w.fund('500.00')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(180)  # exactly 3:00
    r = w.uc.post(_url(sid, 'end'))
    assert r.data['billed_minutes'] == 3
    assert r.data['total_charged'] == '150.00' and r.data['wallet_balance'] == '350.00'


def test_three_minutes_and_one_second_costs_four_minutes(world, clock):
    w = world
    w.fund('500.00')
    sid = w.ready_session()
    clock(0)
    w.uc.post(_url(sid, 'start'))
    clock(181)
    r = w.uc.post(_url(sid, 'end'))
    assert r.data['billed_minutes'] == 4 and r.data['total_charged'] == '200.00'
