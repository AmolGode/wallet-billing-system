from decimal import Decimal

from django.conf import settings
from django.db import models


class InsufficientBalance(Exception):
    pass


class Wallet(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='wallet'
    )
    balance = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(balance__gte=0), name='wallet_balance_non_negative'),
        ]

    def has_balance_for(self, amount):
        return self.balance >= amount

    # credit/debit must be called inside transaction.atomic on a row locked
    # with select_for_update (done in services).
    def credit(self, amount):
        self.balance += amount
        self.save(update_fields=['balance', 'updated_at'])

    def debit(self, amount):
        if not self.has_balance_for(amount):
            raise InsufficientBalance('Insufficient balance')
        self.balance -= amount
        self.save(update_fields=['balance', 'updated_at'])

    def __str__(self):
        return f'{self.user} wallet: {self.balance}'


class RechargeStatus(models.TextChoices):
    PENDING = 'pending', 'Pending'
    SUCCESS = 'success', 'Success'
    FAILED = 'failed', 'Failed'


class RechargeTransaction(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='recharges'
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=64, unique=True)
    # Gateway payment/event id: idempotency key for the callback
    gateway_payment_id = models.CharField(max_length=128, unique=True, null=True, blank=True)
    status = models.CharField(
        max_length=10, choices=RechargeStatus.choices, default=RechargeStatus.PENDING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name='recharge_amount_positive'),
        ]

    @property
    def is_final(self):
        return self.status in (RechargeStatus.SUCCESS, RechargeStatus.FAILED)

    def __str__(self):
        return f'{self.reference} {self.amount} {self.status}'
