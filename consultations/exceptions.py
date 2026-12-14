from rest_framework import status
from rest_framework.exceptions import APIException


class InvalidTransition(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = 'invalid_transition'
    default_detail = 'Invalid state transition.'


class BusinessRuleError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = 'business_rule_violation'
