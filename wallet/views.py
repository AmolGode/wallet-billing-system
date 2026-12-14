from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Wallet
from .permissions import HasCallbackToken
from .serializers import RechargeCallbackSerializer, RechargeInitiateSerializer
from .services import apply_recharge_callback, initiate_recharge


class WalletView(APIView):
    def get(self, request):
        wallet = Wallet.objects.get(user=request.user)
        return Response({'balance': str(wallet.balance)})


class RechargeInitiateView(APIView):
    def post(self, request):
        ser = RechargeInitiateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        txn = initiate_recharge(request.user, ser.validated_data['amount'])
        return Response(
            {'reference': txn.reference, 'amount': str(txn.amount), 'status': txn.status},
            status=status.HTTP_201_CREATED,
        )


class RechargeCallbackView(APIView):
    """Mock payment-gateway webhook. Authenticated with a shared API token (X-API-Token)."""
    permission_classes = [HasCallbackToken]
    authentication_classes = []

    def post(self, request):
        ser = RechargeCallbackSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        txn, credited, balance = apply_recharge_callback(**ser.validated_data)
        return Response({
            'reference': txn.reference,
            'status': txn.status,
            'credited': credited,
            'balance': str(balance),
        })
