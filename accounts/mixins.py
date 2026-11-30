from .models import User


class BranchScopedMixin:
    """
    Filters the queryset so non-super-admins only see their own branch.
    Set `branch_field` to the lookup path to the branch, for example:
      "branch"            -> Inventory, Invoice
      "inventory__branch" -> StockMovement
      "id"                -> Branch itself
    """
    branch_field = "branch"

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.role == User.Role.SUPER_ADMIN:
            return qs
        return qs.filter(**{self.branch_field: user.branch_id})