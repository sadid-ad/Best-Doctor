import html
import json
import re
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

from PIL import Image, ImageOps
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.html import strip_tags
from directory.models import (
    Area,
    Chamber,
    District,
    Division,
    Doctor,
    Hospital,
    Schedule,
    Specialty,
    Upazila,
)
from publishing.models import Article


def plain(value):
    return html.unescape(
        strip_tags(re.sub(r"</(?:p|h[1-6]|li|div)>", "\n", value or "", flags=re.I))
    ).strip()


def slug(row):
    text = unquote(row["slug"])
    if not text or len(text) > 220 or any(c in text for c in "/\\?#"):
        raise CommandError(f"Invalid source slug on WordPress record {row['id']}.")
    return text


class Command(BaseCommand):
    help = "Import a local snapshot. Doctors stay pending, and editorial items become drafts."

    def add_arguments(self, parser):
        parser.add_argument("directory")
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, directory, dry_run, **options):
        root = Path(directory).resolve()
        data = json.loads((root / "public.json").read_text(encoding="utf-8"))
        enrich_path = root / "profiles.json"
        profiles = (
            json.loads(enrich_path.read_text(encoding="utf-8"))
            if enrich_path.is_file()
            else {}
        )
        remaining = list(data["doctor_city"])
        places = {}
        for model, relation in [
            (Division, None),
            (District, "division"),
            (Upazila, "district"),
            (Area, "upazila"),
        ]:
            current = [
                row
                for row in remaining
                if (not row["parent"] if relation is None else row["parent"] in places)
            ]
            for row in current:
                defaults = {"name": plain(row["name"]), "name_bn": plain(row["name"])}
                if relation:
                    defaults[relation] = places[row["parent"]]
                places[row["id"]], _ = model.objects.get_or_create(
                    slug=slug(row), defaults=defaults
                )
                remaining.remove(row)
        if remaining:
            raise CommandError("Location hierarchy requires manual reconciliation.")
        indexes = {}
        for name, model in (
            ("doctor_specialty", Specialty),
            ("doctor_hospital", Hospital),
        ):
            indexes[name] = {}
            for row in data[name]:
                obj, _ = model.objects.get_or_create(
                    slug=slug(row),
                    defaults={
                        "name": plain(row["name"]),
                        "name_bn": plain(row["name"]),
                        "description": plain(row["description"]),
                    },
                )
                indexes[name][row["id"]] = obj
        for kind in ("pages", "posts"):
            for row in data[kind]:
                article, _ = Article.objects.get_or_create(
                    slug=slug(row),
                    defaults={
                        "kind": "blog" if kind == "posts" else "pages",
                        "name": plain(row["title"]["rendered"]),
                        "description": plain(row["excerpt"]["rendered"]),
                        "body": plain(row["content"]["rendered"]),
                        "published": False,
                    },
                )
        tags = {r["id"]: plain(r["name"]) for r in data["doctor_tag"]}
        designations = {r["id"]: plain(r["name"]) for r in data["doctor_designation"]}
        for row in data["doctor"]:
            specialties = [
                indexes["doctor_specialty"][i] for i in row["doctor_specialty"]
            ]
            if not specialties:
                self.stderr.write(f"Doctor {row['id']} needs specialty mapping.")
                continue
            hospitals = [indexes["doctor_hospital"][i] for i in row["doctor_hospital"]]
            title = plain(row["title"]["rendered"])
            obj, created = Doctor.objects.get_or_create(
                slug=slug(row),
                defaults={
                    "name": title,
                    "name_bn": title,
                    "specialty": specialties[0],
                    "hospital": hospitals[0] if hospitals else None,
                    "about": plain(row["content"]["rendered"]),
                    "location": next(
                        (
                            places[i]
                            for i in row["doctor_city"]
                            if isinstance(places.get(i), Upazila)
                        ),
                        None,
                    ),
                    "designation": ", ".join(
                        designations[i] for i in row["doctor_designation"]
                    )[:300],
                    "tags": ", ".join(tags[i] for i in row["doctor_tag"]),
                    "status": "pending",
                },
            )
            profile = profiles.get(str(row["id"]))
            if obj.status == "pending" and not obj.owner_id:
                obj.additional_specialties.add(
                    *[
                        specialty
                        for specialty in specialties
                        if specialty.pk != obj.specialty_id
                    ]
                )
            if profile and obj.status == "pending" and not obj.owner_id:
                allowed = (
                    "degrees",
                    "experience",
                    "gender",
                    "languages",
                    "website",
                    "min_fee",
                    "consultation_types",
                    "services",
                    "designation",
                )
                updates = []
                for key in allowed:
                    value = profile["fields"].get(key)
                    if value not in ("", [], None) and getattr(obj, key) in (
                        "",
                        [],
                        None,
                    ):
                        setattr(obj, key, value)
                        updates.append(key)
                if updates:
                    obj.save(update_fields=updates)
                for chamber in profile["chambers"]:
                    if not chamber["name"]:
                        continue
                    venue, _ = Chamber.objects.get_or_create(
                        doctor=obj,
                        name=chamber["name"],
                        address=chamber["address"],
                        defaults={
                            "phone": chamber["phone"],
                            "fee": chamber["fee"],
                            "hospital": next(
                                (h for h in hospitals if h.name_bn == chamber["name"]),
                                None,
                            ),
                        },
                    )
                    for schedule in chamber["schedules"]:
                        Schedule.objects.get_or_create(chamber=venue, **schedule)
            media = data["media"].get(str(row["featured_media"]))
            if media and not obj.photo and (created or obj.status == "pending"):
                path = (root / media["filename"]).resolve()
                if path.parent != root or path.stat().st_size > 10_000_000:
                    raise CommandError("Invalid media path or size.")
                with Image.open(path) as im:
                    if im.width * im.height > 25_000_000:
                        raise CommandError("Image too large.")
                    image = ImageOps.exif_transpose(im).convert("RGB")
                    image.thumbnail((1000, 1000))
                    output = BytesIO()
                    image.save(output, format="JPEG", quality=88)
                if not dry_run:
                    obj.photo.save(
                        f"wp-{row['featured_media']}.jpg",
                        ContentFile(output.getvalue()),
                    )
        transaction.set_rollback(dry_run)
        self.stdout.write(f"Processed snapshot. Dry run: {dry_run}")
