# branches/views.py
from rest_framework import viewsets

from accounts.mixins import BranchScopedMixin
from accounts.permissions import SuperAdminOrReadOnly
from .models import Branch
from .serializers import BranchSerializer


class BranchViewSet(BranchScopedMixin, viewsets.ModelViewSet):
    queryset = Branch.objects.order_by("id")
    serializer_class = BranchSerializer
    permission_classes = [SuperAdminOrReadOnly]
    branch_field = "id"   # a non-super-admin only sees their own branch

    def perform_destroy(self, instance):
        # Soft delete: users, stock and invoices reference this branch
        instance.is_active = False
        instance.save(update_fields=["is_active"])