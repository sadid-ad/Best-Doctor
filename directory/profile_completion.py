from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import override
from django.views.decorators.cache import never_cache

from accounts.models import User
from accounts.onboarding import listing_plans, plan_content
from accounts.rbac import is_admin
from billing.models import PlanRequest, WooDoctorOrder
from care.channels import SMSClient
from publishing.i18n import get_lang
from .forms import TYPES, save_chamber
from .models import District, Doctor, DoctorProfileCompletion
from .profile_forms import ReviewStep, STEPS, STEP_FORMS, UPLOAD_FIELDS


def stored_chambers(draft):
    saved = draft.details.get("practice", [])
    if isinstance(saved, list):
        return list(saved)
    if not saved:
        return []
    address = draft.details.get("address", {})
    return [{
        "chamber_name": saved.get("clinic"), "chamber_address": saved.get("clinic_address"),
        "chamber_district": address.get("district"), "chamber_city": address.get("city"),
        **saved,
    }]


def step_form(draft, key, language, *, post=None, files=None, partial=False, check_saved=False,
              chamber=None, primary=True):
    details = draft.details if isinstance(draft.details, dict) else {}
    stored_values = chamber if key == "practice" else details.get(key, {})
    stored = dict(stored_values) if isinstance(stored_values, dict) else {}
    if key == "address" and "division" not in stored and str(stored.get("district", "")).isdecimal():
        stored["division"] = (
            District.objects.filter(pk=stored["district"]).values_list("division_id", flat=True).first()
        )
    initial = {**stored, **{name: getattr(draft, name) for name in UPLOAD_FIELDS}}
    if key == "personal":
        owner = draft.owner
        initial.setdefault("name", owner.get_full_name())
        if not draft.doctor_id:
            initial.update(email=owner.email, phone=owner.phone)
    options = {"primary": primary} if key == "practice" else {}
    return STEP_FORMS[key](
        stored if check_saved else post, files, initial=initial, language=language, partial=partial,
        use_required_attribute=False, existing_doctor=draft.doctor_id, **options,
    )


def save_step(draft, key, form, *, chamber_index=None):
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
    if chamber_index is None:
        draft.details[key] = values
    else:
        chambers = stored_chambers(draft)
        chambers[chamber_index:chamber_index + 1] = [values]
        draft.details[key] = chambers
    draft.save()


def practice_url(index):
    return reverse("doctor-profile-step", args=["practice"], query={"chamber": index})


def chamber_limit_error(language):
    return ("চেম্বারের সংখ্যা আপনার প্ল্যানের সীমার মধ্যে রাখুন।" if language == "bn"
            else "Keep the number of chambers within your selected plan limit.")


def edit_chamber(request, draft, plan, language, context):
    chambers = stored_chambers(draft)
    raw_index = request.GET.get("chamber", "0")
    if not raw_index.isascii() or not raw_index.isdigit() or len(raw_index) > 9:
        raise Http404
    index = int(raw_index)
    if index > len(chambers):
        raise Http404
    is_post = request.method == "POST"
    action = request.POST.get("action") if is_post else None
    if action == "remove":
        if index == len(chambers):
            raise Http404
        removed = chambers.pop(index)
        if index == 0 and chambers:
            chambers[0] = {**chambers[0], "languages": removed.get("languages", "")}
        draft.details.update(practice=chambers, resume="practice", resume_chamber=0)
        draft.save()
        return redirect(practice_url(0))

    limit = plan.chamber_limit
    can_add = limit is None or len(chambers) < limit
    can_save_and_add = limit is None or len(chambers) + (index == len(chambers)) < limit
    context.update(
        chambers=chambers, chamber_index=index, can_add_chamber=can_add,
        can_save_and_add_chamber=can_save_and_add,
    )
    if index == len(chambers) and not can_add:
        context["capacity_error"] = chamber_limit_error(language)
        return render(request, "directory/profile_completion.html", context, status=400 if is_post else 200)

    form = step_form(
        draft, "practice", language, chamber=chambers[index] if index < len(chambers) else {},
        primary=index == 0, post=request.POST if is_post else None, partial=action == "save",
    )
    if is_post and form.is_valid():
        draft.details.update(resume="practice" if action in ("save", "add") else "documents", resume_chamber=index)
        save_step(draft, "practice", form, chamber_index=index)
        if action == "save":
            messages.success(request, form.text("Your progress has been saved.", "আপনার অগ্রগতি সংরক্ষণ করা হয়েছে।"))
            return redirect(practice_url(index))
        if action == "add":
            next_index = len(stored_chambers(draft))
            if limit is None or next_index < limit:
                return redirect(practice_url(next_index))
        return redirect("doctor-profile-step", step="documents")
    context["form"] = form
    return render(request, "directory/profile_completion.html", context)


def review_application(draft, language, *, historical=False):
    index = 1 if language == "bn" else 0
    validated = {}
    incomplete = []
    sections = []
    for key, title in STEPS.items():
        if key == "practice":
            forms = [
                step_form(draft, key, language, check_saved=True, chamber=row, primary=number == 0,
                          partial=historical and isinstance(draft.details.get(key), dict))
                for number, row in enumerate(stored_chambers(draft))
            ]
        else:
            forms = [step_form(draft, key, language, check_saved=True)]
        if not forms:
            incomplete.append(key)
            sections.append((title[index], None, practice_url(0)))
        for number, form in enumerate(forms):
            valid = form.is_valid()
            if not valid and key not in incomplete:
                incomplete.append(key)
            if key == "practice":
                section_title = f"চেম্বার {number + 1}" if index else f"Chamber {number + 1}"
                url = practice_url(number)
            else:
                section_title = title[index]
                url = reverse("doctor-profile-step", args=[key])
            sections.append((section_title, list(form.review_rows()) if valid else None, url))
        validated[key] = forms
    return validated, incomplete, sections


def submit_profile(draft, plan, validated):
    from care.notifications import payment_notice, profile_submitted
    person, professional, address = (
        validated[key][0].cleaned_data for key in ("personal", "professional", "address")
    )
    chambers = [form.cleaned_data for form in validated["practice"]]
    primary = chambers[0]
    slug = slugify(person["name"], allow_unicode=True)[:170] or "doctor"
    paid = plan.code != "basic"
    doctor = Doctor.objects.create(
        owner=draft.owner, name=person["name"], slug=f"{slug}-{uuid4().hex[:8]}",
        review_name=person["name"], review_email=person["email"],
        gender=person["gender"], registration_id=(professional["registration_id"] or professional["bmdc"]).upper(),
        degrees=professional["degrees"], qualifications=professional["qualifications"],
        specialty=professional["specialty"], department=professional["department"],
        experience=professional["experience"], about=professional["about"],
        hospital=primary["hospital"], location=address["city"], languages=primary["languages"],
        min_fee=min(row["fee"] for row in chambers), max_fee=max(row["fee"] for row in chambers),
        consultation_types=[TYPES[0]],
        status="inactive" if paid else "pending", requested_plan=plan.code,
    )
    draft.doctor = doctor
    draft.bmdc_number = professional["bmdc"].upper() or None
    draft.details["personal"].update(email=person["email"], phone=person["phone"])
    draft.details["consent"] = True
    draft.save(update_fields=["details", "doctor", "bmdc_number"])
    for chamber in chambers:
        save_chamber(
            doctor, name=chamber["chamber_name"], clinic_name=chamber["clinic"],
            hospital=chamber["hospital"], location=chamber["chamber_city"], address=chamber["chamber_address"],
            phone=chamber["clinic_phone"], fee=chamber["fee"],
            days=chamber["days"], opens=chamber["opens"], closes=chamber["closes"],
        )
    if paid:
        record = PlanRequest.objects.create(
            doctor=doctor, plan=plan, months=plan.term_months, quoted_usd=plan.checkout_total_usd,
        )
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
    if owner.role != "doctor" or not owner.is_active:
        raise PermissionDenied
    if Doctor.objects.filter(owner=owner).exists():
        return redirect("dashboard")
    is_post = request.method == "POST"
    plans = listing_plans()
    if is_post and step in ("practice", "review"):
        plans = plans.select_for_update()
    plan = plans.filter(pk=owner.onboarding_plan_id).first()
    if not plan or (SMSClient().is_configured() and not owner.phone_verified):
        return redirect("doctor-onboarding")

    draft = DoctorProfileCompletion.objects.filter(owner=owner).first() or DoctorProfileCompletion(owner=owner)
    if step is None:
        resume = draft.details.get("resume", "personal")
        if resume == "practice":
            return redirect(practice_url(draft.details.get("resume_chamber", 0)))
        return redirect("doctor-profile-step", step=resume)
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
    with override(language):
        if step == "practice":
            return edit_chamber(request, draft, plan, language, context)
        if step == "review":
            validated, incomplete, sections = review_application(draft, language)
            if plan.chamber_limit is not None and len(validated["practice"]) > plan.chamber_limit:
                context["capacity_error"] = chamber_limit_error(language)
                if "practice" not in incomplete:
                    incomplete.append("practice")
            consent = ReviewStep(request.POST if is_post else None, language=language)
            if is_post and not incomplete and consent.is_valid():
                try:
                    with transaction.atomic():
                        response = submit_profile(draft, plan, validated)
                except IntegrityError:
                    consent.add_error(None, consent.text(
                        "This registration number or account already has a profile.",
                        "এই নিবন্ধন নম্বর বা অ্যাকাউন্টের একটি প্রোফাইল ইতিমধ্যে রয়েছে।",
                    ))
                else:
                    if plan.code == "basic":
                        messages.success(request, consent.text(
                            "Application submitted successfully. No payment is required for Basic.",
                            "আবেদন সফলভাবে জমা হয়েছে। বেসিক প্ল্যানে কোনো পেমেন্ট লাগবে না।",
                        ))
                    return response
            context.update(
                form=consent,
                sections=sections,
                incomplete=incomplete,
                plan_content=plan_content(plan.code, plan, language),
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
                if next_step == "practice":
                    draft.details["resume_chamber"] = 0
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
        _, _, sections = review_application(draft, language, historical=True)
        return render(request, "directory/profile_completion.html", {
            "draft": draft, "sections": sections, "admin_review": True,
            "title": "পর্যালোচনার জন্য জমা দেওয়া প্রোফাইল" if index else "Submitted doctor profile",
        })
