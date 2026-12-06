from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.text import slugify
from django.utils.translation import override
from django.views.decorators.cache import never_cache

from accounts.models import User
from accounts.onboarding import listing_plans
from accounts.rbac import is_admin
from billing.models import PlanRequest, WooDoctorOrder
from care.channels import SMSClient
from publishing.i18n import get_lang
from .forms import TYPES, save_primary_chamber
from .models import Doctor, DoctorProfileCompletion
from .profile_forms import ReviewStep, STEPS, STEP_FORMS, UPLOAD_FIELDS


def step_form(draft, key, language, *, post=None, files=None, partial=False, check_saved=False):
    stored = draft.details.get(key, {})
    initial = {**stored, **{name: getattr(draft, name) for name in UPLOAD_FIELDS}}
    if key == "personal":
        owner = draft.owner
        initial.setdefault("name", owner.get_full_name())
        if not draft.doctor_id:
            initial.update(email=owner.email, phone=owner.phone)
    return STEP_FORMS[key](
        stored if check_saved else post, files, initial=initial, language=language, partial=partial,
        use_required_attribute=False, existing_doctor=draft.doctor_id,
    )


def save_step(draft, key, form):
    values = {}
    for name, field in form.fields.items():
        if field.disabled:
            continue
        if name in UPLOAD_FIELDS:
            if name in form.files:
                previous = getattr(draft, name)
                if previous:
                    transaction.on_commit(lambda storage=previous.storage, path=previous.name: storage.delete(path))
                setattr(draft, name, form.cleaned_data[name])
        else:
            values[name] = form[name].value()
    draft.details[key] = values
    draft.save()


def submit_profile(draft, plan, validated):
    from care.notifications import payment_notice, profile_submitted
    person, professional, address, practice = (
        validated[key].cleaned_data for key in ("personal", "professional", "address", "practice")
    )
    slug = slugify(person["name"], allow_unicode=True)[:170] or "doctor"
    paid = plan.code != "basic"
    doctor = Doctor.objects.create(
        owner=draft.owner, name=person["name"], slug=f"{slug}-{uuid4().hex[:8]}",
        review_name=person["name"], review_email=person["email"],
        gender=person["gender"], registration_id=professional["registration_id"].upper(),
        degrees=professional["degrees"], qualifications=professional["qualifications"],
        specialty=professional["specialty"], department=professional["department"],
        experience=professional["experience"], about=professional["about"],
        hospital=practice["hospital"], location=address["city"], languages=practice["languages"],
        min_fee=practice["fee"], max_fee=practice["fee"], consultation_types=[TYPES[0]],
        status="inactive" if paid else "pending", requested_plan=plan.code,
    )
    draft.doctor = doctor
    draft.bmdc_number = professional["bmdc"].upper() or None
    draft.details["personal"].update(email=person["email"], phone=person["phone"])
    draft.details["consent"] = True
    draft.save(update_fields=["details", "doctor", "bmdc_number"])
    save_primary_chamber(
        doctor, name=practice["clinic"], address=practice["clinic_address"], phone=practice["clinic_phone"],
        fee=practice["fee"], days=practice["days"], opens=practice["opens"], closes=practice["closes"],
    )
    if paid:
        record = PlanRequest.objects.create(doctor=doctor, plan=plan, months=1, quoted_usd=plan.monthly_usd)
        WooDoctorOrder.objects.create(request=record)
        payment_notice("doctor", record.pk, "payment_new")
    else:
        profile_submitted(doctor)
    return redirect("doctor-checkout" if paid else "dashboard")


@login_required
@never_cache
@transaction.atomic
def complete_profile(request, step=None):
    if step is not None and step not in (*STEPS, "review"):
        raise Http404
    owner = User.objects.select_for_update().get(pk=request.user.pk)
    if owner.role != "doctor" or not owner.is_active or not owner.email_verified:
        raise PermissionDenied
    if Doctor.objects.filter(owner=owner).exists():
        return redirect("dashboard")
    plan = listing_plans().filter(pk=owner.onboarding_plan_id).first()
    if not plan or (SMSClient().is_configured() and not owner.phone_verified):
        return redirect("doctor-onboarding")

    draft = DoctorProfileCompletion.objects.filter(owner=owner).first() or DoctorProfileCompletion(owner=owner)
    if step is None:
        return redirect("doctor-profile-step", step=draft.details.get("resume", "personal"))
    language = get_lang(request)
    index = 1 if language == "bn" else 0
    steps = {**STEPS, "review": ("Review and submit", "পর্যালোচনা ও জমা")}
    navigation = [(key, label[index]) for key, label in steps.items()]
    context = {
        "step": step, "navigation": navigation, "title": steps[step][index],
        "step_number": list(steps).index(step) + 1, "step_count": len(steps),
        "uploads": [name for name in UPLOAD_FIELDS if getattr(draft, name)],
        "draft": draft if draft.pk else None,
        "plan": plan,
    }
    is_post = request.method == "POST"
    with override(language):
        if step == "review":
            validated = {key: step_form(draft, key, language, check_saved=True) for key in STEPS}
            incomplete = [key for key, form in validated.items() if not form.is_valid()]
            consent = ReviewStep(request.POST if is_post else None, language=language)
            if is_post and not incomplete and consent.is_valid():
                try:
                    with transaction.atomic():
                        return submit_profile(draft, plan, validated)
                except IntegrityError:
                    consent.add_error(None, consent.text(
                        "This registration number or account already has a profile.",
                        "এই নিবন্ধন নম্বর বা অ্যাকাউন্টের একটি প্রোফাইল ইতিমধ্যে রয়েছে।",
                    ))
            context.update(
                form=consent,
                sections=[
                    (key, steps[key][index], list(form.review_rows()) if key not in incomplete else None)
                    for key, form in validated.items()
                ],
                incomplete=incomplete,
            )
        else:
            partial = is_post and request.POST.get("action") == "save"
            form = step_form(
                draft, step, language, post=request.POST if is_post else None,
                files=request.FILES if is_post else None, partial=partial,
            )
            if is_post and form.is_valid():
                next_step = step if partial else list(steps)[context["step_number"]]
                draft.details["resume"] = next_step
                save_step(draft, step, form)
                if partial:
                    messages.success(request, form.text(
                        "Your progress has been saved.", "আপনার অগ্রগতি সংরক্ষণ করা হয়েছে।",
                    ))
                return redirect("doctor-profile-step", step=next_step)
            context["form"] = form
        return render(request, "directory/profile_completion.html", context)


@login_required
@never_cache
def review_profile(request, pk):
    if not is_admin(request.user) or not request.user.has_perm("directory.change_doctor"):
        raise PermissionDenied
    draft = DoctorProfileCompletion.objects.select_related("doctor").filter(doctor_id=pk).first()
    if not draft or draft.doctor.awaiting_woo_payment():
        raise Http404
    language = get_lang(request)
    index = 1 if language == "bn" else 0
    with override(language):
        sections = []
        for key, label in STEPS.items():
            form = step_form(draft, key, language, check_saved=True)
            valid = form.is_valid()
            sections.append((key, label[index], list(form.review_rows()) if valid else None))
        return render(request, "directory/profile_completion.html", {
            "draft": draft, "sections": sections, "admin_review": True,
            "title": "পর্যালোচনার জন্য জমা দেওয়া প্রোফাইল" if index else "Submitted doctor profile",
        })
