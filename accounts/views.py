from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from .mixins import BranchScopedMixin
from .models import User
from .permissions import IsBranchAdminOrAbove
from .serializers import UserSerializer


class UserViewSet(
    BranchScopedMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """No DELETE on purpose: deactivate users with is_active=false so history stays intact."""
    queryset = User.objects.select_related("branch").order_by("id")
    serializer_class = UserSerializer
    permission_classes = [IsBranchAdminOrAbove]
    branch_field = "branch"


class MeView(APIView):
    @extend_schema(responses=UserSerializer)
    def get(self, request):
        return Response(UserSerializer(request.user, context={"request": request}).data)