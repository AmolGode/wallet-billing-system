import math
from decimal import Decimal

from django.conf import settings
from django.db import models

MIN_BALANCE_MINUTES = 5


class SessionStatus(models.TextChoices):
    UNASSIGNED = 'unassigned', 'Unassigned'
    ASSIGNED = 'assigned', 'Assigned'
    ACCEPTED = 'accepted_by_provider', 'Accepted by provider'
    IN_PROGRESS = 'in_progress', 'In progress'
    COMPLETED = 'completed', 'Completed'


class Session(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='sessions_as_user'
    )
    provider = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        null=True, blank=True, related_name='sessions_as_provider',
    )
    status = models.CharField(
        max_length=30, choices=SessionStatus.choices, default=SessionStatus.UNASSIGNED
    )
    # Copied from the provider when the session starts, then fixed
    rate_per_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    billed_minutes = models.PositiveIntegerField(default=0)
    total_charged = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    # user | provider | system: Insufficient Balance
    ended_by = models.CharField(max_length=64, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # one in_progress session per user
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(status='in_progress'),
                name='one_active_session_per_user',
            ),
        ]

    @property
    def is_active(self):
        return self.status == SessionStatus.IN_PROGRESS

    @property
    def is_finished(self):
        return self.status == SessionStatus.COMPLETED

    @property
    def min_balance_required(self):
        if self.rate_per_min is None:
            return None
        return self.rate_per_min * MIN_BALANCE_MINUTES

    def billable_minutes(self, now):
        """
        Minutes charged by `now`: ceil(elapsed / 60), at least 1 (minute 1 is
        charged at start). Minute k is due once elapsed > (k - 1) * 60, so a
        session of exactly 3:00 costs 3 minutes, and 3:01 costs 4.
        """
        if self.started_at is None:
            return 0
        elapsed = (now - self.started_at).total_seconds()
        return max(1, math.ceil(elapsed / 60))

    def pending_minutes(self, now):
        return max(0, self.billable_minutes(now) - self.billed_minutes)

    def duration_seconds(self, now):
        if self.started_at is None:
            return 0
        end = self.ended_at or now
        return int((end - self.started_at).total_seconds())

    def __str__(self):
        return f'Session {self.pk} [{self.status}]'


class SessionStateHistory(models.Model):
    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name='history')
    from_status = models.CharField(max_length=30, null=True, blank=True)
    to_status = models.CharField(max_length=30)
    action = models.CharField(max_length=30)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='+',
    )  # null = system
    reason = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']


class BillingEntry(models.Model):
    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name='billing_entries')
    minute_index = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['minute_index']
        constraints = [
            models.UniqueConstraint(fields=['session', 'minute_index'], name='unique_minute_per_session'),
        ]
