from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from .channels import dispatch_external_notification
from .models import Notification


def notify(user, message):
    notification = Notification.objects.create(user=user, message=message)
    if user.email:
        transaction.on_commit(lambda: send_mail(
            "Best Doctor dashboard update", "You have a new update in your Best Doctor dashboard.",
            settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True
        ), robust=True)
    if getattr(user, "phone", ""):
        transaction.on_commit(lambda: dispatch_external_notification(user, message), robust=True)
    return notification
