from django.core.mail import send_mail
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from accounts.models import User
from billing.models import Plan, PlanRequest, Subscription
from billing.reconciliation import add_months, reconcile
from care.notifications import notify


@transaction.atomic
def finish_review(doctor, actor=None):
    doctor = type(doctor).objects.select_for_update().get(pk=doctor.pk)
    if doctor.status == "approved":
        if doctor.awaiting_woo_payment():
            raise ValidationError("The WooCommerce payment must be verified before approval.")
        paid_request = PlanRequest.objects.filter(
            doctor=doctor, status="pending", woo_order__status="settled",
        ).first()
        if paid_request:
            reconcile(paid_request.pk, actor, {}, verified_woo=True)
        profile = getattr(doctor, "profile_completion", None)
        if profile and profile.portrait and not doctor.photo:
            with profile.portrait.open("rb") as portrait:
                doctor.photo.save(profile.portrait.name.rsplit("/", 1)[-1], portrait, save=False)
            doctor.save(update_fields=["photo"])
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
                    starts=start, expires=add_months(start, doctor.owner.onboarding_plan.term_months),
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
    if doctor.review_note:
        message += f"\n\nAdmin note: {doctor.review_note}"
    if doctor.owner_id:
        event = f"profile_{doctor.status}" if doctor.status in ("approved", "rejected") else "account_activity"
        notify(doctor.owner, event=event, reference=doctor.pk)
    recipient = doctor.owner.email if doctor.owner_id else doctor.review_email
    if recipient and (doctor.status == "rejected" or not doctor.owner_id):
        transaction.on_commit(
            lambda: send_mail(
                "Best Doctor profile review",
                message,
                None,
                [recipient],
                fail_silently=True,
            )
        )
