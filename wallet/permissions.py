import hmac

from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.permissions import BasePermission

HEADER = 'X-API-Token'


class InvalidCallbackToken(APIException):
    # APIException (not AuthenticationFailed) so DRF keeps 401 instead of turning it into 403
    status_code = status.HTTP_401_UNAUTHORIZED
    default_detail = 'Invalid or missing callback API token.'
    default_code = 'invalid_callback_token'


class HasCallbackToken(BasePermission):
    """
    Shared-secret check for the (mock) payment gateway webhook.
    The gateway must send the secret in the X-API-Token header.
    Fails closed: if no secret is configured, every call is rejected.
    """

    def has_permission(self, request, view):
        expected = getattr(settings, 'RECHARGE_CALLBACK_TOKEN', '') or ''
        given = request.headers.get(HEADER, '')
        if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
            raise InvalidCallbackToken()
        return True
