from decimal import Decimal

import pytest
from django.conf import settings
from rest_framework.test import APIClient

from accounts.services import register_user
from wallet.models import RechargeTransaction, Wallet

RECHARGE = '/api/v1/wallet/recharge/'
CALLBACK = '/api/v1/wallet/recharge/callback/'


@pytest.fixture
def uc(db):
    user, token = register_user('amol', 'Pass@123', 'USER')
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")
    c.user = user
    return c


def _ref(c, amount='500.00'):
    return c.post(RECHARGE, {'amount': amount}, format='json').data['reference']


def _cb(ref, pid='pay_1', status='success'):
    return APIClient().post(
        CALLBACK, {'reference': ref, 'gateway_payment_id': pid, 'status': status}, format='json',
        HTTP_X_API_TOKEN=settings.RECHARGE_CALLBACK_TOKEN,
    )


def _balance(c):
    return Wallet.objects.get(user=c.user).balance


def test_recharge_requires_auth(db):
    assert APIClient().post(RECHARGE, {'amount': '10'}, format='json').status_code == 401


def test_recharge_rejects_missing_or_bad_amount(uc):
    assert uc.post(RECHARGE, {}, format='json').status_code == 400
    assert uc.post(RECHARGE, {'amount': 'abc'}, format='json').status_code == 400
    assert uc.post(RECHARGE, {'amount': '10.123'}, format='json').status_code == 400
    assert RechargeTransaction.objects.count() == 0


def test_callback_rejects_bad_payload(uc):
    ref = _ref(uc)
    tok = {'HTTP_X_API_TOKEN': settings.RECHARGE_CALLBACK_TOKEN}
    assert APIClient().post(CALLBACK, {}, format='json', **tok).status_code == 400
    assert APIClient().post(CALLBACK, {'reference': ref, 'status': 'success'}, format='json', **tok).status_code == 400
    assert _cb(ref, status='pending').status_code == 400
    assert _cb(ref, status='refunded').status_code == 400
    assert _balance(uc) == 0
    assert RechargeTransaction.objects.get(reference=ref).status == 'pending'


def test_failed_then_late_success_does_not_credit(uc):
    ref = _ref(uc)
    assert _cb(ref, pid='pay_1', status='failed').data['status'] == 'failed'
    r = _cb(ref, pid='pay_2', status='success')
    assert r.status_code == 200 and r.data['credited'] is False and r.data['status'] == 'failed'
    assert _balance(uc) == 0


def test_success_then_failed_does_not_debit_or_flip(uc):
    ref = _ref(uc)
    _cb(ref, pid='pay_1', status='success')
    r = _cb(ref, pid='pay_1', status='failed')
    assert r.data['credited'] is False and r.data['status'] == 'success'
    assert _balance(uc) == Decimal('500.00')


def test_duplicate_callback_with_different_payment_id_still_credits_once(uc):
    ref = _ref(uc)
    assert _cb(ref, pid='pay_1').data['credited'] is True
    assert _cb(ref, pid='pay_2').data['credited'] is False
    assert _balance(uc) == Decimal('500.00')
    assert RechargeTransaction.objects.get(reference=ref).gateway_payment_id == 'pay_1'


def test_many_duplicates(uc):
    ref = _ref(uc)
    results = [_cb(ref).data['credited'] for _ in range(10)]
    assert results.count(True) == 1
    assert _balance(uc) == Decimal('500.00')


def test_two_recharges_accumulate(uc):
    _cb(_ref(uc, '100.00'), pid='p1')
    _cb(_ref(uc, '250.50'), pid='p2')
    assert _balance(uc) == Decimal('350.50')


def test_each_recharge_credits_its_own_users_wallet(db):
    u1, t1 = register_user('a', 'Pass@123', 'USER')
    u2, t2 = register_user('b', 'Pass@123', 'USER')
    c2 = APIClient()
    c2.credentials(HTTP_AUTHORIZATION=f"Bearer {t2['access']}")
    ref = _ref(c2, '70.00')
    _cb(ref, pid='p9')
    assert Wallet.objects.get(user=u1).balance == 0
    assert Wallet.objects.get(user=u2).balance == Decimal('70.00')


# ---------- callback API token ----------

def _raw_cb(ref, **headers):
    return APIClient().post(
        CALLBACK, {'reference': ref, 'gateway_payment_id': 'pay_t', 'status': 'success'},
        format='json', **headers,
    )


def test_callback_without_token_is_401_and_does_not_credit(uc):
    ref = _ref(uc)
    r = _raw_cb(ref)
    assert r.status_code == 401
    assert _balance(uc) == 0
    assert RechargeTransaction.objects.get(reference=ref).status == 'pending'


def test_callback_with_wrong_token_is_401(uc):
    ref = _ref(uc)
    assert _raw_cb(ref, HTTP_X_API_TOKEN='wrong').status_code == 401
    assert _raw_cb(ref, HTTP_X_API_TOKEN='').status_code == 401
    # a user JWT is not the gateway token
    assert _raw_cb(ref, HTTP_AUTHORIZATION='Bearer abc').status_code == 401
    assert _balance(uc) == 0


def test_callback_with_correct_token_credits(uc):
    ref = _ref(uc)
    r = _raw_cb(ref, HTTP_X_API_TOKEN=settings.RECHARGE_CALLBACK_TOKEN)
    assert r.status_code == 200 and r.data['credited'] is True


def test_callback_fails_closed_when_no_token_configured(uc, settings):
    settings.RECHARGE_CALLBACK_TOKEN = ''
    ref = _ref(uc)
    assert _raw_cb(ref, HTTP_X_API_TOKEN='').status_code == 401
    assert _raw_cb(ref, HTTP_X_API_TOKEN='anything').status_code == 401
    assert _balance(uc) == 0
