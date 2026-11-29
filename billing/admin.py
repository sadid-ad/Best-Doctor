from django.contrib import admin
from .models import Subscription, Payment, Plan, PlanRequest

admin.site.register([Subscription, Payment, Plan, PlanRequest])

from .models import PatientPlan
admin.site.register(PatientPlan)
