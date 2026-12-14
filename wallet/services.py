import uuid
from datetime import date

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, ValidationError

from .models import RechargeStatus, RechargeTransaction, Wallet


def _new_reference():
    return f'RCH-{date.today():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}'


def initiate_recharge(user, amount):
    """Create a pending recharge. Nothing is credited yet."""
    return RechargeTransaction.objects.create(
        user=user, amount=amount, reference=_new_reference()
    )


def apply_recharge_callback(reference, gateway_payment_id, status):
    """
    Idempotent mock-gateway callback.
    Returns (transaction, credited, balance).
    The wallet is credited only on the pending -> success change; the
    gateway_payment_id is unique, and rows are locked, so duplicate or
    concurrent callbacks never credit twice.
    """
    with transaction.atomic():
        try:
            txn = RechargeTransaction.objects.select_for_update().get(reference=reference)
        except RechargeTransaction.DoesNotExist:
            raise NotFound('Unknown recharge reference.')

        wallet = Wallet.objects.select_for_update().get(user_id=txn.user_id)

        # Already processed (duplicate callback): do nothing.
        if txn.is_final:
            return txn, False, wallet.balance

        # Same gateway payment id must not belong to another recharge.
        if RechargeTransaction.objects.filter(
            gateway_payment_id=gateway_payment_id
        ).exclude(pk=txn.pk).exists():
            raise ValidationError(
                {'gateway_payment_id': 'This gateway_payment_id is already used by another recharge.'}
            )

        try:
            with transaction.atomic():
                txn.gateway_payment_id = gateway_payment_id
                if status == RechargeStatus.SUCCESS:
                    txn.status = RechargeStatus.SUCCESS
                    txn.save(update_fields=['gateway_payment_id', 'status', 'updated_at'])
                    wallet.credit(txn.amount)
                    return txn, True, wallet.balance
                txn.status = RechargeStatus.FAILED
                txn.save(update_fields=['gateway_payment_id', 'status', 'updated_at'])
                return txn, False, wallet.balance
        except IntegrityError:
            raise ValidationError(
                {'gateway_payment_id': 'This gateway_payment_id is already used by another recharge.'}
            )
