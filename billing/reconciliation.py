from calendar import monthrange

from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from django.utils import timezone

from directory.models import Doctor
from care.notifications import payment_notice
from .models import Payment, PlanRequest, Subscription, WooDoctorOrder


def add_months(value, months):
    year, month = divmod(value.year * 12 + value.month - 1 + months, 12)
    return value.replace(
        year=year, month=month + 1, day=min(value.day, monthrange(year, month + 1)[1])
    )


@transaction.atomic
def reconcile(request_id, actor, data, *, verified_woo=False):
    doctor_id = PlanRequest.objects.values_list("doctor_id", flat=True).get(pk=request_id)
    doctor = Doctor.objects.select_for_update().get(pk=doctor_id)
    request = (
        PlanRequest.objects.select_for_update()
        .select_related("plan")
        .get(pk=request_id)
    )
    if request.status != "pending":
        raise ValidationError("This request already has a decision.")
    order = WooDoctorOrder.objects.filter(request=request).first()
    if order:
        if (
            (not verified_woo and (order.requires_profile_review or data.get("decision") != "process"))
            or order.status != "settled" or order.amount != request.quoted_usd
        ):
            raise ValidationError("This request requires verified WooCommerce payment and profile approval.")
        data = {
            "decision": "process", "verified": True,
            "reference": order.transaction_id, "amount": order.amount,
        }
    if data["decision"] == "decline":
        request.status = "declined"
    else:
        plan = request.plan
        if (
            plan.chamber_limit is not None
            and doctor.chambers.filter(active=True).count() > plan.chamber_limit
        ):
            raise ValidationError(
                "The doctor currently has more chambers than this plan allows."
            )
        paid = plan.code != "basic"
        usd = request.quoted_usd is not None
        expected_amount = request.quoted_usd if usd else (
            plan.monthly_bdt * request.months if plan.monthly_bdt is not None else None
        )
        if usd and doctor.status != "approved":
            raise ValidationError("Approve the doctor profile before granting a paid term.")
        if paid and (expected_amount is None or expected_amount <= 0):
            raise ValidationError("Configure the approved price first.")
        if paid and (
            not data.get("verified")
            or not data.get("reference")
            or data.get("amount") != expected_amount
            or (request.checkout_reference and data["reference"] != request.checkout_reference)
        ):
            raise ValidationError(
                "Verify the merchant receipt, exact quoted amount and unique transaction reference."
            )
        now = timezone.now()
        last = (
            Subscription.objects.filter(doctor=doctor, expires__gt=now)
            .filter(models.Q(plan__code="basic") | models.Q(payment__status="settled"))
            .order_by("-expires")
            .first()
        )
        start = last.expires if last else now
        subscription = Subscription.objects.create(
            doctor=doctor,
            plan=plan,
            starts=start,
            expires=add_months(start, request.months),
        )
        if paid:
            try:
                with transaction.atomic():
                    Payment.objects.create(
                        subscription=subscription,
                        reference=data["reference"],
                        amount=data["amount"],
                        currency="USD" if usd else "BDT",
                        status="settled",
                    )
            except IntegrityError as exc:
                raise ValidationError(
                    "This merchant reference has already been reconciled."
                ) from exc
        request.subscription = subscription
        request.status = "processed"
        if paid:
            payment_notice("doctor", request.pk, "payment_success", doctor.owner)
    request.reviewed_by = actor
    request.reviewed_at = timezone.now()
    request.save(update_fields=["status", "subscription", "reviewed_by", "reviewed_at"])
    if request.status == "declined" and request.plan.code != "basic":
        payment_notice("doctor", request.pk, "payment_failed")
