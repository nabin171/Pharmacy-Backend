from django.db.models import Min, Q, Sum
from django.db.models.functions import Coalesce
from django.db.models.deletion import ProtectedError
from rest_framework import viewsets
from rest_framework.exceptions import ValidationError

from accounts.models import User
from accounts.permissions import SuperAdminOrReadOnly
from .models import Batch, Category, Medicine
from .serializers import BatchSerializer, CategorySerializer, MedicineSerializer


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.order_by("name")
    serializer_class = CategorySerializer
    permission_classes = [SuperAdminOrReadOnly]

    def perform_destroy(self, instance):
        try:
            instance.delete()
        except ProtectedError:
            raise ValidationError("Category still has medicines; cannot delete.")


class MedicineViewSet(viewsets.ModelViewSet):
    serializer_class = MedicineSerializer
    permission_classes = [SuperAdminOrReadOnly]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # schema generation, no real user
            return self.serializer_class.Meta.model.objects.none()
        user = self.request.user
        branch_q = Q()
        if user.role != User.Role.SUPER_ADMIN:
            branch_q = Q(batches__inventory__branch_id=user.branch_id)

        qs = Medicine.objects.select_related("category").annotate(
            quantity=Coalesce(Sum("batches__inventory__quantity", filter=branch_q), 0),
            nearest_expiry=Min(
                "batches__expiry_date",
                filter=branch_q & Q(batches__inventory__quantity__gt=0),
            ),
        ).order_by("name")

        if self.action == "list":
            qs = qs.filter(is_active=True)
        return qs

    def perform_destroy(self, instance):
        # Soft delete: invoices reference this medicine's batches
        instance.is_active = False
        instance.save(update_fields=["is_active"])


class BatchViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = BatchSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # schema generation, no real user
            return self.serializer_class.Meta.model.objects.none()
        user = self.request.user
        qs = Batch.objects.select_related("medicine")
        if user.role != User.Role.SUPER_ADMIN:
            qs = qs.filter(inventory__branch_id=user.branch_id).distinct()
        return qs.order_by("expiry_date")