import csv
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from PIL import Image, ImageOps, UnidentifiedImageError
from directory.models import Doctor


class Command(BaseCommand):
    help = "Attach reviewed local WordPress portraits from a doctor_slug,filename CSV and media root."

    def add_arguments(self, parser):
        parser.add_argument("mapping")
        parser.add_argument("media_root")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, mapping, media_root, dry_run, **options):
        root = Path(media_root).resolve(strict=True)
        with open(mapping, encoding="utf-8-sig", newline="") as stream:
            for n, row in enumerate(csv.DictReader(stream), 2):
                doctor = Doctor.objects.filter(slug=row.get("doctor_slug")).first()
                path = (root / row.get("filename", "")).resolve()
                if (
                    not doctor
                    or not path.is_relative_to(root)
                    or not path.is_file()
                    or path.stat().st_size > 8_000_000
                ):
                    raise CommandError(f"Row {n}: invalid doctor or media path.")
                try:
                    with Image.open(path) as image:
                        if (
                            image.format not in ("PNG", "JPEG", "WEBP")
                            or image.width * image.height > 20_000_000
                        ):
                            raise CommandError(f"Row {n}: unsupported image.")
                        image = ImageOps.exif_transpose(image).convert("RGB")
                        image.thumbnail((1000, 1000))
                        output = BytesIO()
                        image.save(output, format="JPEG", quality=88, optimize=True)
                except (
                    UnidentifiedImageError,
                    OSError,
                    Image.DecompressionBombError,
                ) as error:
                    raise CommandError(f"Row {n}: invalid image.") from error
                if not dry_run:
                    data = output.getvalue()
                    if doctor.photo:
                        with doctor.photo.open("rb") as current:
                            if current.read() == data:
                                continue
                    doctor.photo.save(
                        uuid4().hex + ".jpg", ContentFile(data), save=False
                    )
                    doctor.status = "pending"
                    doctor.save(update_fields=["photo", "status"])
                self.stdout.write(f"Row {n} validated.")
