from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from rest_framework import permissions

ROLE_ADMIN = "admin"
ROLE_DOCTOR = "doctor"
ROLE_PATIENT = "patient"
ALLOWED_ROLES = (ROLE_ADMIN, ROLE_DOCTOR, ROLE_PATIENT)


def is_admin(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and user.role == ROLE_ADMIN
        and user.is_staff
    )


def is_doctor(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and user.role == ROLE_DOCTOR
    )


def is_patient(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and user.role == ROLE_PATIENT
    )


def admin_required(*permissions):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not is_admin(request.user) or not request.user.has_perms(permissions):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator


def role_required(*roles):
    """Restrict a Django view to active users holding one of the given application roles."""

    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            user = request.user
            if not user.is_active:
                raise PermissionDenied
            if ROLE_ADMIN in roles and is_admin(user):
                return view_func(request, *args, **kwargs)
            if user.role != ROLE_ADMIN and user.role in roles:
                return view_func(request, *args, **kwargs)
            raise PermissionDenied

        return _wrapped

    return decorator


class IsAdminRole(permissions.BasePermission):
    def has_permission(self, request, view):
        return is_admin(request.user)


class IsDoctorRole(permissions.BasePermission):
    def has_permission(self, request, view):
        return is_doctor(request.user)


class IsPatientRole(permissions.BasePermission):
    def has_permission(self, request, view):
        return is_patient(request.user)
