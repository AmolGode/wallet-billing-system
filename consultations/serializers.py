from rest_framework import serializers

from wallet.models import Wallet

from .models import Session, SessionStateHistory


class AssignSerializer(serializers.Serializer):
    provider_id = serializers.IntegerField()


class HistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = SessionStateHistory
        fields = ['from_status', 'to_status', 'action', 'actor', 'reason', 'created_at']


class SessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Session
        fields = [
            'id', 'status', 'user', 'provider', 'rate_per_min', 'started_at', 'ended_at',
            'billed_minutes', 'total_charged', 'ended_by',
        ]


class SessionDetailSerializer(SessionSerializer):
    history = HistorySerializer(many=True, read_only=True)

    class Meta(SessionSerializer.Meta):
        fields = SessionSerializer.Meta.fields + ['history']


def session_payload(session, **extra):
    """Session fields + current wallet balance of the session owner."""
    data = dict(SessionSerializer(session).data)
    data['wallet_balance'] = str(Wallet.objects.get(user_id=session.user_id).balance)
    data.update(extra)
    return data
