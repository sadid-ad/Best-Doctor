from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from .models import Doctor
from .models import DoctorProfileCompletion
from .profile_forms import UPLOAD_FIELDS
from accounts.rbac import admin_required, is_admin


@admin_required("directory.change_doctor")
def document(request, pk):
    doctor = get_object_or_404(Doctor, pk=pk)
    if not doctor.document:
        raise Http404
    return FileResponse(
        doctor.document.open("rb"),
        as_attachment=True,
        filename="verification.pdf",
        content_type="application/octet-stream",
    )


@login_required
def profile_upload(request, pk, field):
    if field not in UPLOAD_FIELDS:
        raise Http404
    draft = get_object_or_404(DoctorProfileCompletion, pk=pk)
    if draft.owner_id != request.user.pk and not (
        is_admin(request.user) and request.user.has_perm("directory.change_doctor")
        and (draft.doctor_id or request.user.has_perm("accounts.view_user"))
    ):
        raise PermissionDenied
    upload = getattr(draft, field)
    if not upload:
        raise Http404
    try:
        stream = upload.open("rb")
    except FileNotFoundError:
        raise Http404
    response = FileResponse(
        stream, as_attachment=True, filename=f"{field}.{'jpg' if field == 'portrait' else 'pdf'}",
        content_type="application/octet-stream",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
