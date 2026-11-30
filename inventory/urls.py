from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import InventoryViewSet, StockInView, StockMovementViewSet

router = DefaultRouter()
router.register("inventory", InventoryViewSet, basename="inventory")
router.register("stock-movements", StockMovementViewSet, basename="stock-movement")

# stock-in MUST come before the router, or "stock-in" gets read as an inventory id
urlpatterns = [path("inventory/stock-in/", StockInView.as_view())] + router.urls