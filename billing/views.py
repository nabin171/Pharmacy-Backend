from drf_spectacular.utils import extend_schema
from rest_framework import viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from accounts.mixins import BranchScopedMixin
from accounts.models import User
from inventory.services import StockError
from .models import Invoice
from .serializers import InvoiceCreateSerializer, InvoiceSerializer
from .services import BillingError, create_invoice


class InvoiceViewSet(BranchScopedMixin, viewsets.ReadOnlyModelViewSet):
    """
    POST returns 201 (new invoice), 200 (retry with same idempotency_key),
    400 (bad input) or 409 (insufficient stock).
    """
    queryset = Invoice.objects.select_related("branch").prefetch_related(
        "items__batch__medicine"
    ).order_by("-created_at")
    serializer_class = InvoiceSerializer
    branch_field = "branch"

    @extend_schema(request=InvoiceCreateSerializer, responses={201: InvoiceSerializer, 200: InvoiceSerializer})
    def create(self, request):
        s = InvoiceCreateSerializer(data=request.data)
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
                raise PermissionDenied("You cannot create invoices for another branch.")

        try:
            invoice, created = create_invoice(
                user=user, branch=branch, items=data["items"],
                idempotency_key=data["idempotency_key"],
                discount=data["discount"], customer_name=data["customer_name"],
            )
        except BillingError as e:
            raise ValidationError({"detail": str(e)})
        except StockError as e:
            return Response({"detail": str(e)}, status=409)

        invoice = self.get_queryset().get(pk=invoice.pk)
        return Response(InvoiceSerializer(invoice).data, status=201 if created else 200)
