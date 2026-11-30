from django.conf import settings
from django.core.mail import get_connection, send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Test configured Django email/SMTP connection and send a test email."

    def add_arguments(self, parser):
        parser.add_argument(
            "--to",
            dest="recipient",
            default="",
            help="Recipient email address (defaults to EMAIL_HOST_USER).",
        )

    def handle(self, *args, **options):
        recipient = (options.get("recipient") or settings.EMAIL_HOST_USER or "").strip()
        if not recipient:
            raise CommandError(
                "No recipient specified and EMAIL_HOST_USER is empty. Pass --to <email>."
            )

        self.stdout.write(f"EMAIL_BACKEND: {settings.EMAIL_BACKEND}")
        self.stdout.write(f"EMAIL_HOST: {settings.EMAIL_HOST}:{settings.EMAIL_PORT} (TLS={settings.EMAIL_USE_TLS})")
        self.stdout.write(f"EMAIL_HOST_USER configured: {bool(settings.EMAIL_HOST_USER)}")
        self.stdout.write(f"EMAIL_HOST_PASSWORD configured: {bool(settings.EMAIL_HOST_PASSWORD)}")
        self.stdout.write(f"DEFAULT_FROM_EMAIL: {settings.DEFAULT_FROM_EMAIL}")

        try:
            conn = get_connection(fail_silently=False)
            conn.open()
            self.stdout.write(self.style.SUCCESS("SMTP/email backend connection opened successfully."))
            sent = send_mail(
                subject="BEST DOCTORS — SMTP Test Email",
                message="This is a test email from your BEST DOCTORS Django configuration.",
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[recipient],
                connection=conn,
                fail_silently=False,
            )
            conn.close()
        except Exception as exc:
            raise CommandError(f"Email test failed ({type(exc).__name__}): {exc}") from exc

        if sent:
            self.stdout.write(self.style.SUCCESS(f"Test email sent successfully to {recipient}."))
        else:
            raise CommandError("send_mail returned 0 (no message sent).")
