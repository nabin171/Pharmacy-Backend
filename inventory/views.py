from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.mixins import BranchScopedMixin
from accounts.models import User
from accounts.permissions import IsBranchAdminOrAbove
from .models import Inventory, StockMovement
from .serializers import (
    InventorySerializer, StockAdjustSerializer,
    StockInSerializer, StockMovementSerializer,
)
from .services import StockError, adjust_stock, stock_in


class InventoryViewSet(BranchScopedMixin, viewsets.ReadOnlyModelViewSet):
    queryset = Inventory.objects.select_related("batch__medicine").order_by("id")
    serializer_class = InventorySerializer
    branch_field = "branch"

    @extend_schema(request=StockAdjustSerializer, responses=InventorySerializer)
    @action(detail=True, methods=["post"], permission_classes=[IsBranchAdminOrAbove])
    def adjust(self, request, pk=None):
        inventory = self.get_object()   # branch-scoped: other branches give 404
        s = StockAdjustSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            inv = adjust_stock(
                user=request.user, inventory_id=inventory.pk,
                change=s.validated_data["change"], note=s.validated_data["note"],
            )
        except StockError as e:
            raise ValidationError({"change": str(e)})
        return Response(InventorySerializer(inv).data)


class StockInView(APIView):
    permission_classes = [IsBranchAdminOrAbove]

    @extend_schema(request=StockInSerializer, responses={201: InventorySerializer})
    def post(self, request):
        s = StockInSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        user = request.user

        if user.role == User.Role.SUPER_ADMIN:
            branch = data.get("branch")
            if branch is None:
                raise ValidationError({"branch": "Required for super admin."})
        else:
            branch = user.branch
            requested = data.get("branch")
            if requested and requested.pk != user.branch_id:
                raise PermissionDenied("You cannot modify another branch's stock.")

        try:
            inv = stock_in(
                user=user, branch=branch, medicine=data["medicine"],
                batch_number=data["batch_number"], expiry_date=data["expiry_date"],
                quantity=data["quantity"], note=data["note"],
            )
        except StockError as e:
            raise ValidationError({"detail": str(e)})
        return Response(InventorySerializer(inv).data, status=201)


class StockMovementViewSet(BranchScopedMixin, viewsets.ReadOnlyModelViewSet):
    queryset = StockMovement.objects.select_related("inventory").order_by("-created_at")
    serializer_class = StockMovementSerializer
    branch_field = "inventory__branch"