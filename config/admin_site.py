from django.contrib.admin import AdminSite
from django.contrib.admin.apps import AdminConfig

from accounts.rbac import is_admin


class BestDoctorsAdminSite(AdminSite):
    def has_permission(self, request):
        return is_admin(request.user)


class BestDoctorsAdminConfig(AdminConfig):
    default_site = "config.admin_site.BestDoctorsAdminSite"
