from django.contrib import admin
from .models import GovAlert, HelplineRegistry


@admin.register(GovAlert)
class GovAlertAdmin(admin.ModelAdmin):
    list_display = ('id', 'sos_event', 'channel', 'lead_department', 'delivery_status', 'sent_at')
    list_filter = ('channel', 'lead_department', 'delivery_status')


@admin.register(HelplineRegistry)
class HelplineRegistryAdmin(admin.ModelAdmin):
    list_display = ('public_helpline', 'official_name', 'department_key', 'state', 'district', 'is_active', 'last_verified_date')
    list_filter = ('state', 'department_key', 'is_active')
    search_fields = ('official_name', 'public_helpline', 'district', 'service_id')
