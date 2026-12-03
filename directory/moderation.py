from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from billing.models import Plan, PlanRequest, Subscription
from billing.reconciliation import add_months
from care.views import alert


@transaction.atomic
def finish_review(doctor):
    doctor = type(doctor).objects.select_for_update().get(pk=doctor.pk)
    if doctor.status == "approved":
        if doctor.owner_id:
            User.objects.filter(pk=doctor.owner_id).update(
                is_active=True,
                awaiting_activation=False,
            )
            User.objects.filter(pk=doctor.owner_id, role="patient").update(
                role="doctor"
            )
        if (doctor.requested_plan == "basic" and doctor.owner_id
                and doctor.owner.onboarding_plan_id
                and doctor.owner.onboarding_plan.code == "basic"):
            if not Subscription.objects.filter(doctor=doctor).exists():
                start = timezone.now()
                Subscription.objects.create(
                    doctor=doctor, plan=doctor.owner.onboarding_plan,
                    starts=start, expires=add_months(start, 1),
                )
        if doctor.requested_plan in ("standard", "pro") and not PlanRequest.objects.filter(
            doctor=doctor, quoted_usd__isnull=False
        ).exists():
            plan = Plan.objects.get(code=doctor.requested_plan)
            PlanRequest.objects.get_or_create(
                doctor=doctor, status="pending", defaults={"plan": plan, "months": 1}
            )
    elif doctor.status in ("rejected", "suspended") and doctor.owner_id:
        User.objects.filter(pk=doctor.owner_id).update(is_active=False)
    message = f"Profile review status: {doctor.status}."
    if doctor.owner_id:
        transaction.on_commit(lambda: alert(doctor.owner, message))
    elif doctor.review_email:
        transaction.on_commit(
            lambda: send_mail(
                "Best Doctor profile review",
                message,
                None,
                [doctor.review_email],
                fail_silently=True,
            )
        )
