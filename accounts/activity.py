from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType


def record_admin_action(actor, subject, action, *, flag=CHANGE):
    entry = LogEntry.objects.create(
        user=actor, content_type=ContentType.objects.get_for_model(subject),
        object_id=str(subject.pk), object_repr=str(subject)[:200],
        action_flag=flag, change_message=action,
    )
    if action in {"admin_created", "doctor_created", "doctor_suspend", "doctor_reactivate",
                  "doctor_deleted", "doctor_deactivate", "account_updated", "claim_approved"}:
        from care.notifications import notify_admins
        notify_admins("account_activity", key=f"admin-log:{entry.pk}", reference=entry.pk)
    return entry
