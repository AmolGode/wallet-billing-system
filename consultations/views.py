from django.db.models import Q
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsConsumer, IsProvider

from . import services
from .models import Session
from .serializers import AssignSerializer, SessionDetailSerializer, SessionSerializer, session_payload


class SessionListCreateView(APIView):
    def get_permissions(self):
        return [IsConsumer()] if self.request.method == 'POST' else super().get_permissions()

    def post(self, request):
        session = services.create_session(request.user)
        return Response(session_payload(session), status=status.HTTP_201_CREATED)

    def get(self, request):
        qs = Session.objects.filter(
            Q(user=request.user) | Q(provider=request.user)
        ).order_by('-id')
        return Response(SessionSerializer(qs, many=True).data)


class SessionDetailView(APIView):
    def get(self, request, pk):
        try:
            session = Session.objects.prefetch_related('history').get(pk=pk)
        except Session.DoesNotExist:
            raise NotFound('Session not found.')
        if request.user.id not in (session.user_id, session.provider_id):
            raise PermissionDenied('You are not part of this session.')
        return Response(SessionDetailSerializer(session).data)


class AssignView(APIView):
    permission_classes = [IsConsumer]

    def post(self, request, pk):
        ser = AssignSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        session = services.assign_session(pk, request.user, ser.validated_data['provider_id'])
        return Response(session_payload(session))


class AcceptView(APIView):
    permission_classes = [IsProvider]

    def post(self, request, pk):
        return Response(session_payload(services.accept_session(pk, request.user)))


class StartView(APIView):
    permission_classes = [IsConsumer]

    def post(self, request, pk):
        return Response(session_payload(services.start_session(pk, request.user)))


class BillView(APIView):
    def post(self, request, pk):
        session, charged = services.bill_session(pk, request.user)
        return Response(session_payload(session, charged_now=str(charged)))


class EndView(APIView):
    def post(self, request, pk):
        return Response(session_payload(services.end_session(pk, request.user)))
