from django.contrib.auth.decorators import permission_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from .models import Doctor


@permission_required("directory.change_doctor", raise_exception=True)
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
