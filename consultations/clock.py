from django.utils import timezone


def now():
    """Single source of 'current time'. Tests patch this to fake elapsed minutes."""
    return timezone.now()
