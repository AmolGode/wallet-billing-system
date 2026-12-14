from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from accounts.services import register_user
from wallet.models import Wallet

BASE = '/api/v1/sessions/'
T0 = datetime(2026, 12, 14, 13, 0, 0, tzinfo=timezone.utc)


def make_client(token):
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")
    return c


@pytest.fixture
def clock(monkeypatch):
    state = {'now': T0}
    monkeypatch.setattr('consultations.clock.now', lambda: state['now'])

    def set_at(seconds):
        state['now'] = T0 + timedelta(seconds=seconds)
    return set_at


class World:
    """user (amol), provider (doc, rate 50) plus a second user and provider."""

    def fund(self, amount, user=None):
        w = Wallet.objects.get(user=user or self.user)
        w.balance = Decimal(amount)
        w.save()

    def ready_session(self, client=None, provider=None):
        """create -> assign -> accept; returns session id."""
        uc = client or self.uc
        prov = provider or self.provider
        pc = self.pc if prov == self.provider else self.pc2
        sid = uc.post(BASE, {}, format='json').data['id']
        assert uc.post(f'{BASE}{sid}/assign/', {'provider_id': prov.id}, format='json').status_code == 200
        assert pc.post(f'{BASE}{sid}/accept/').status_code == 200
        return sid


@pytest.fixture
def world(db, clock):
    w = World()
    w.user, ut = register_user('amol', 'Pass@123', 'USER')
    w.provider, pt = register_user('doc', 'Pass@123', 'PROVIDER', rate_per_min=Decimal('50.00'))
    w.user2, ut2 = register_user('other', 'Pass@123', 'USER')
    w.provider2, pt2 = register_user('doc2', 'Pass@123', 'PROVIDER', rate_per_min=Decimal('20.00'))
    w.uc, w.pc = make_client(ut), make_client(pt)
    w.uc2, w.pc2 = make_client(ut2), make_client(pt2)
    return w
