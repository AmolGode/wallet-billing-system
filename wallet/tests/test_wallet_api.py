import threading
from decimal import Decimal

import pytest
from django.conf import settings
from django.db import connection
from rest_framework.test import APIClient

from accounts.services import register_user
from wallet.models import RechargeTransaction, Wallet

WALLET = '/api/v1/wallet/'
RECHARGE = '/api/v1/wallet/recharge/'
CALLBACK = '/api/v1/wallet/recharge/callback/'


@pytest.fixture
def user_client(db):
    user, token = register_user('amol', 'Pass@123', 'USER')
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")
    return user, c


def _initiate(c, amount='500.00'):
    r = c.post(RECHARGE, {'amount': amount}, format='json')
    assert r.status_code == 201
    return r.data['reference']


def _callback(reference, pid='pay_1', status='success'):
    return APIClient().post(
        CALLBACK, {'reference': reference, 'gateway_payment_id': pid, 'status': status}, format='json',
        HTTP_X_API_TOKEN=settings.RECHARGE_CALLBACK_TOKEN,
    )


def test_balance_starts_at_zero(user_client):
    _, c = user_client
    r = c.get(WALLET)
    assert r.status_code == 200 and r.data['balance'] == '0.00'


def test_wallet_requires_auth(db):
    assert APIClient().get(WALLET).status_code == 401


def test_recharge_initiate_is_pending_and_does_not_credit(user_client):
    user, c = user_client
    r = c.post(RECHARGE, {'amount': '500.00'}, format='json')
    assert r.status_code == 201
    assert r.data['status'] == 'pending' and r.data['reference'].startswith('RCH-')
    assert Wallet.objects.get(user=user).balance == 0


def test_recharge_rejects_bad_amount(user_client):
    _, c = user_client
    assert c.post(RECHARGE, {'amount': '0'}, format='json').status_code == 400
    assert c.post(RECHARGE, {'amount': '-5'}, format='json').status_code == 400


def test_callback_success_credits_wallet(user_client):
    user, c = user_client
    ref = _initiate(c)
    r = _callback(ref)
    assert r.status_code == 200
    assert r.data['credited'] is True and r.data['balance'] == '500.00'
    assert c.get(WALLET).data['balance'] == '500.00'


def test_duplicate_callback_credits_only_once(user_client):
    user, c = user_client
    ref = _initiate(c)
    first, second = _callback(ref), _callback(ref)
    assert first.data['credited'] is True
    assert second.status_code == 200 and second.data['credited'] is False
    assert Wallet.objects.get(user=user).balance == Decimal('500.00')


def test_failed_callback_does_not_credit(user_client):
    user, c = user_client
    ref = _initiate(c)
    r = _callback(ref, status='failed')
    assert r.data['status'] == 'failed' and r.data['credited'] is False
    assert Wallet.objects.get(user=user).balance == 0


def test_same_gateway_payment_id_on_another_recharge_is_400(user_client):
    user, c = user_client
    ref1, ref2 = _initiate(c), _initiate(c)
    assert _callback(ref1, pid='pay_X').status_code == 200
    assert _callback(ref2, pid='pay_X').status_code == 400
    assert Wallet.objects.get(user=user).balance == Decimal('500.00')


def test_unknown_reference_is_404(db):
    assert _callback('RCH-NOPE').status_code == 404


@pytest.mark.django_db(transaction=True)
def test_concurrent_callbacks_credit_once():
    user, token = register_user('amol', 'Pass@123', 'USER')
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")
    ref = _initiate(c)
    results = []

    def hit():
        try:
            results.append(_callback(ref).data['credited'])
        finally:
            connection.close()

    threads = [threading.Thread(target=hit) for _ in range(5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert results.count(True) == 1
    assert Wallet.objects.get(user=user).balance == Decimal('500.00')
    assert RechargeTransaction.objects.get(reference=ref).status == 'success'
