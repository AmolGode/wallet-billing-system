from decimal import Decimal

from rest_framework import serializers

from .models import RechargeStatus


class RechargeInitiateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))


class RechargeCallbackSerializer(serializers.Serializer):
    reference = serializers.CharField(max_length=64)
    gateway_payment_id = serializers.CharField(max_length=128)
    status = serializers.ChoiceField(choices=[RechargeStatus.SUCCESS, RechargeStatus.FAILED])
