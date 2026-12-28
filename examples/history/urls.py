from django.contrib import admin
from django.urls import path
from backroom import site_urls
from ledgerroom.django.models import Record
from examples.stock.operations import replay
from examples.stock.schemas import receipts


class HistorySite(admin.AdminSite):
    site_header = "Stock history"

    def has_permission(self, request):
        return super().has_permission(request) and request.user.is_superuser


site = HistorySite()


@admin.register(Record, site=site)
class History(admin.ModelAdmin):
    actions = None
    list_display = ("event_id", "tenant", "stream", "revision", "delivery")
    list_select_related = ("pending", "archivereceipt")
    ordering = ("tenant", "stream", "-revision")
    search_fields = ("tenant", "stream", "event_id")
    readonly_fields = (
        "tenant",
        "stream",
        "revision",
        "event_id",
        "kind",
        "balance",
        "delivery",
        "last_failure",
        "retained",
    )
    fields = readonly_fields

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .filter(stream__startswith="stock:", kind__in=receipts.kinds)
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Stock at revision")
    def balance(self, obj):
        history = Record.objects.filter(
            tenant=obj.tenant, stream=obj.stream, revision__lte=obj.revision
        ).order_by("revision")
        try:
            return replay(row.event() for row in history.iterator())
        except (KeyError, ValueError, TypeError):
            return "Incomplete or unsupported history"

    @admin.display(description="Delivery")
    def delivery(self, obj):
        if hasattr(obj, "pending"):
            count = obj.pending.archive_failures
            return f"Archive failures: {count}" if count else "Pending"
        return (
            "Archive receipt recorded"
            if hasattr(obj, "archivereceipt")
            else "No archive receipt"
        )

    @admin.display(description="Last failed archive attempt")
    def last_failure(self, obj):
        return getattr(getattr(obj, "pending", None), "last_failure_at", None)

    @admin.display(description="Retention deadline at verification")
    def retained(self, obj):
        return getattr(getattr(obj, "archivereceipt", None), "retain_until", None)


urlpatterns = [path("admin/", site_urls(site))]
