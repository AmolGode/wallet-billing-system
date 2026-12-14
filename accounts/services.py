from django.db import transaction
from rest_framework_simplejwt.tokens import RefreshToken

from wallet.models import Wallet

from .models import User


def issue_tokens(user):
    """JWT pair for a user: {'access': ..., 'refresh': ...}."""
    refresh = RefreshToken.for_user(user)
    return {'access': str(refresh.access_token), 'refresh': str(refresh)}


@transaction.atomic
def register_user(username, password, role, rate_per_min=None):
    user = User.objects.create_user(
        username=username, password=password, role=role, rate_per_min=rate_per_min
    )
    Wallet.objects.create(user=user)
    return user, issue_tokens(user)
