from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.TextChoices):
    USER = 'USER', 'User'
    PROVIDER = 'PROVIDER', 'Provider'


class User(AbstractUser):
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.USER)
    # Only meaningful for PROVIDER
    rate_per_min = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rate_per_min__isnull=True)
                | models.Q(rate_per_min__gt=0),
                name='user_rate_positive',
            ),
        ]

    @property
    def is_provider(self):
        return self.role == Role.PROVIDER

    @property
    def is_consumer(self):
        return self.role == Role.USER
