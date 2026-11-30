from rest_framework.permissions import BasePermission, SAFE_METHODS

from .models import User


class IsSuperAdmin(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return u.is_authenticated and u.role == User.Role.SUPER_ADMIN


class IsBranchAdminOrAbove(BasePermission):
    """Super Admin or Branch Admin."""
    def has_permission(self, request, view):
        u = request.user
        return u.is_authenticated and u.role in (
            User.Role.SUPER_ADMIN, User.Role.BRANCH_ADMIN,
        )


class SuperAdminOrReadOnly(BasePermission):
    """Anyone logged in can read; only Super Admin can write."""
    def has_permission(self, request, view):
        u = request.user
        if not u.is_authenticated:
            return False
        if request.method in SAFE_METHODS:
            return True
        return u.role == User.Role.SUPER_ADMIN


class BranchAdminOrReadOnly(BasePermission):
    """Anyone logged in can read; Branch Admin and above can write."""
    def has_permission(self, request, view):
        u = request.user
        if not u.is_authenticated:
            return False
        if request.method in SAFE_METHODS:
            return True
        return u.role in (User.Role.SUPER_ADMIN, User.Role.BRANCH_ADMIN)