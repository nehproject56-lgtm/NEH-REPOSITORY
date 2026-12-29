from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import (EmergencyContact, PlatformSettings, ProviderDocument, ProviderProfile, ProviderService,
                     ServiceCategory)


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "icon", "is_emergency", "is_popular", "order"]
    list_editable = ["is_emergency", "is_popular", "order"]
    prepopulated_fields = {"slug": ("name",)}


class ProviderServiceInline(admin.TabularInline):
    model = ProviderService
    extra = 0


def file_link(document):
    """NID and license files are private, so the admin opens them through a checked view."""
    if not document.pk:
        return "-"
    return format_html('<a href="{}" target="_blank">Open file</a>', reverse("providers:document_file", args=[document.pk]))


class ProviderDocumentInline(admin.TabularInline):
    """Shown on the provider page for reading. Approve or reject from the Provider documents page."""
    model = ProviderDocument
    extra = 0
    can_delete = False
    show_change_link = True
    fields = readonly_fields = ["document_type", "title", "open_file", "status", "admin_note", "uploaded_at"]

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="File")
    def open_file(self, obj):
        return file_link(obj)


@admin.register(ProviderProfile)
class ProviderProfileAdmin(admin.ModelAdmin):
    list_display = ["display_name", "location", "status", "is_featured", "availability", "created_at"]
    list_filter = ["status", "availability", "categories"]
    list_editable = ["is_featured"]
    search_fields = ["display_name", "location", "user__email"]
    filter_horizontal = ["categories"]
    inlines = [ProviderDocumentInline, ProviderServiceInline]
    actions = ["verify_providers", "reject_providers", "suspend_providers"]

    @admin.action(description="Verify selected providers (show them to customers)")
    def verify_providers(self, request, queryset):
        n = queryset.update(status=ProviderProfile.VERIFIED, status_note="")
        self.message_user(request, f"{n} provider(s) verified.")

    @admin.action(description="Reject selected providers")
    def reject_providers(self, request, queryset):
        n = queryset.update(status=ProviderProfile.REJECTED)
        self.message_user(request, f"{n} provider(s) rejected. Open a provider to write the reason in 'Status note'.")

    @admin.action(description="Suspend selected providers")
    def suspend_providers(self, request, queryset):
        n = queryset.update(status=ProviderProfile.SUSPENDED)
        self.message_user(request, f"{n} provider(s) suspended.")


@admin.register(ProviderDocument)
class ProviderDocumentAdmin(admin.ModelAdmin):
    list_display = ["provider", "document_type", "title", "open_file", "status", "uploaded_at", "reviewed_at"]
    list_filter = ["status", "document_type"]
    search_fields = ["provider__display_name", "provider__user__email"]
    fields = ["provider", "document_type", "title", "open_file", "replaces", "status", "admin_note", "uploaded_at", "reviewed_at"]
    readonly_fields = ["provider", "document_type", "title", "open_file", "replaces", "uploaded_at", "reviewed_at"]
    actions = ["approve_documents", "reject_documents"]

    def has_add_permission(self, request):
        return False  # only providers upload documents

    @admin.display(description="File")
    def open_file(self, obj):
        return file_link(obj)

    def save_model(self, request, obj, form, change):
        if "status" in form.changed_data and obj.status == ProviderDocument.APPROVED:
            obj.approve()
        elif "status" in form.changed_data and obj.status == ProviderDocument.REJECTED:
            obj.reject()
        else:
            super().save_model(request, obj, form, change)

    @admin.action(description="Approve selected documents")
    def approve_documents(self, request, queryset):
        waiting = queryset.filter(status=ProviderDocument.PENDING)
        n = len([document.approve() for document in waiting])
        self.message_user(request, f"{n} document(s) approved.")

    @admin.action(description="Reject selected documents")
    def reject_documents(self, request, queryset):
        waiting = queryset.filter(status=ProviderDocument.PENDING)
        n = len([document.reject() for document in waiting])
        self.message_user(request, f"{n} document(s) rejected. Open a document to write the reason in 'Admin note'.")


@admin.register(EmergencyContact)
class EmergencyContactAdmin(admin.ModelAdmin):
    list_display = ["name", "phone", "category", "order"]
    list_editable = ["order"]


@admin.register(PlatformSettings)
class PlatformSettingsAdmin(admin.ModelAdmin):
    list_display = ["__str__", "fee_type", "fee_value", "minimum_fee", "sos_fee"]

    def has_add_permission(self, request):
        return not PlatformSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
