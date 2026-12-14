from datetime import timedelta
from decimal import Decimal

from consultations.models import BillingEntry, Session
from wallet.models import Wallet

from .conftest import BASE, T0


def _ready_session(w):
    return w.ready_session()


def test_happy_flow(world, clock):
    w = world
    w.fund('500.00')

    r = w.uc.post(BASE, {}, format='json')
    assert r.status_code == 201 and r.data['status'] == 'unassigned'
    sid = r.data['id']

    r = w.uc.post(f'{BASE}{sid}/assign/', {'provider_id': w.provider.id}, format='json')
    assert r.data['status'] == 'assigned' and r.data['provider'] == w.provider.id

    r = w.pc.post(f'{BASE}{sid}/accept/')
    assert r.data['status'] == 'accepted_by_provider'

    clock(0)
    r = w.uc.post(f'{BASE}{sid}/start/')
    assert r.status_code == 200
    assert r.data['status'] == 'in_progress' and r.data['rate_per_min'] == '50.00'
    assert r.data['billed_minutes'] == 1 and r.data['wallet_balance'] == '450.00'

    clock(70)  # minute 2 has begun
    r = w.uc.post(f'{BASE}{sid}/bill/')
    assert r.data['billed_minutes'] == 2 and r.data['charged_now'] == '50.00'
    assert r.data['wallet_balance'] == '400.00'

    clock(90)
    r = w.uc.post(f'{BASE}{sid}/end/')
    assert r.status_code == 200
    assert r.data['status'] == 'completed' and r.data['ended_by'] == 'user'
    assert r.data['billed_minutes'] == 2 and r.data['total_charged'] == '100.00'
    assert r.data['wallet_balance'] == '400.00'

    detail = w.uc.get(f'{BASE}{sid}/').data
    assert [h['action'] for h in detail['history']] == ['create', 'assign', 'accept', 'start', 'end_user']


def test_provider_can_end_session(world, clock):
    w = world
    w.fund('500.00')
    sid = _ready_session(w)
    clock(0)
    w.uc.post(f'{BASE}{sid}/start/')
    clock(30)
    r = w.pc.post(f'{BASE}{sid}/end/')
    assert r.data['status'] == 'completed' and r.data['ended_by'] == 'provider'


def test_duplicate_billing_does_not_charge_twice(world, clock):
    w = world
    w.fund('500.00')
    sid = _ready_session(w)
    clock(0)
    w.uc.post(f'{BASE}{sid}/start/')
    clock(65)
    first = w.uc.post(f'{BASE}{sid}/bill/')
    second = w.uc.post(f'{BASE}{sid}/bill/')
    assert first.data['charged_now'] == '50.00'
    assert second.data['charged_now'] == '0.00'
    assert Wallet.objects.get(user=w.user).balance == Decimal('400.00')
    assert BillingEntry.objects.filter(session_id=sid).count() == 2


def test_balance_runs_out_ends_session_by_system(world, clock):
    w = world
    w.fund('250.00')  # exactly 5 x 50: allowed to start, pays 5 minutes
    sid = _ready_session(w)
    clock(0)
    w.uc.post(f'{BASE}{sid}/start/')
    clock(301)  # minute 6 due, wallet is 0
    r = w.uc.post(f'{BASE}{sid}/bill/')
    assert r.data['status'] == 'completed'
    assert r.data['ended_by'] == 'system: Insufficient Balance'
    assert r.data['billed_minutes'] == 5 and r.data['wallet_balance'] == '0.00'
    s = Session.objects.get(pk=sid)
    assert s.ended_at == T0 + timedelta(minutes=5)


def test_cannot_start_below_five_minutes_of_balance(world):
    w = world
    w.fund('249.00')
    sid = _ready_session(w)
    r = w.uc.post(f'{BASE}{sid}/start/')
    assert r.status_code == 400
    assert Session.objects.get(pk=sid).status == 'accepted_by_provider'
    assert Wallet.objects.get(user=w.user).balance == Decimal('249.00')


def test_invalid_transition_returns_400(world):
    w = world
    sid = w.uc.post(BASE, {}, format='json').data['id']
    r = w.uc.post(f'{BASE}{sid}/end/')
    assert r.status_code == 400
    assert 'unassigned' in r.data['detail']
