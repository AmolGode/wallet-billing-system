from rest_framework.permissions import BasePermission


class IsConsumer(BasePermission):
    message = 'Only a USER can do this.'

    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and u.is_consumer)


class IsProvider(BasePermission):
    message = 'Only a PROVIDER can do this.'

    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and u.is_provider)
