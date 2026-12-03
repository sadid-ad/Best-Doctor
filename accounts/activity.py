from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.contenttypes.models import ContentType


def record_admin_action(actor, subject, action, *, flag=CHANGE):
    return LogEntry.objects.create(
        user=actor, content_type=ContentType.objects.get_for_model(subject),
        object_id=str(subject.pk), object_repr=str(subject)[:200],
        action_flag=flag, change_message=action,
    )
