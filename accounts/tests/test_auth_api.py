import pytest
from rest_framework.test import APIClient

from wallet.models import Wallet

REGISTER = '/api/v1/auth/register/'
LOGIN = '/api/v1/auth/login/'


@pytest.fixture
def client():
    return APIClient()


@pytest.mark.django_db
def test_register_user_creates_wallet_and_jwt(client):
    r = client.post(REGISTER, {'username': 'amol', 'password': 'Pass@123', 'role': 'USER'}, format='json')
    assert r.status_code == 201
    assert r.data['role'] == 'USER'
    assert r.data['access'] and r.data['refresh']
    assert Wallet.objects.get(user_id=r.data['id']).balance == 0


@pytest.mark.django_db
def test_register_provider_with_rate(client):
    r = client.post(
        REGISTER,
        {'username': 'doc', 'password': 'Pass@123', 'role': 'PROVIDER', 'rate_per_min': '50.00'},
        format='json',
    )
    assert r.status_code == 201
    from accounts.models import User
    assert str(User.objects.get(username='doc').rate_per_min) == '50.00'


@pytest.mark.django_db
def test_register_provider_without_rate_is_400(client):
    r = client.post(REGISTER, {'username': 'doc', 'password': 'Pass@123', 'role': 'PROVIDER'}, format='json')
    assert r.status_code == 400


@pytest.mark.django_db
def test_register_duplicate_username_is_400(client):
    body = {'username': 'amol', 'password': 'Pass@123', 'role': 'USER'}
    assert client.post(REGISTER, body, format='json').status_code == 201
    assert client.post(REGISTER, body, format='json').status_code == 400


@pytest.mark.django_db
def test_login_returns_jwt_pair_and_role(client):
    client.post(REGISTER, {'username': 'amol', 'password': 'Pass@123', 'role': 'USER'}, format='json')
    r = client.post(LOGIN, {'username': 'amol', 'password': 'Pass@123'}, format='json')
    assert r.status_code == 200
    assert r.data['role'] == 'USER' and r.data['access'] and r.data['refresh']


@pytest.mark.django_db
def test_login_wrong_password_is_400(client):
    client.post(REGISTER, {'username': 'amol', 'password': 'Pass@123', 'role': 'USER'}, format='json')
    r = client.post(LOGIN, {'username': 'amol', 'password': 'wrong'}, format='json')
    assert r.status_code == 400


@pytest.mark.django_db
def test_access_token_works_as_bearer_and_refresh_issues_new_one(client):
    reg = client.post(REGISTER, {'username': 'amol', 'password': 'Pass@123', 'role': 'USER'}, format='json').data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {reg['access']}")
    assert client.get('/api/v1/wallet/').status_code == 200

    client.credentials()  # no auth for the refresh call
    r = client.post('/api/v1/auth/refresh/', {'refresh': reg['refresh']}, format='json')
    assert r.status_code == 200 and r.data['access']
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert client.get('/api/v1/wallet/').status_code == 200


@pytest.mark.django_db
def test_invalid_expired_and_wrong_type_tokens_are_401(client):
    from datetime import timedelta

    from rest_framework_simplejwt.tokens import AccessToken

    from accounts.models import User
    reg = client.post(REGISTER, {'username': 'amol', 'password': 'Pass@123', 'role': 'USER'}, format='json').data

    client.credentials(HTTP_AUTHORIZATION='Bearer not.a.jwt')
    assert client.get('/api/v1/wallet/').status_code == 401

    expired = AccessToken.for_user(User.objects.get(username='amol'))
    expired.set_exp(lifetime=-timedelta(seconds=5))
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {expired}')
    assert client.get('/api/v1/wallet/').status_code == 401

    client.credentials(HTTP_AUTHORIZATION=f"Bearer {reg['refresh']}")  # refresh token is not an access token
    assert client.get('/api/v1/wallet/').status_code == 401

    client.credentials(HTTP_AUTHORIZATION=f"Token {reg['access']}")  # old scheme no longer accepted
    assert client.get('/api/v1/wallet/').status_code == 401
