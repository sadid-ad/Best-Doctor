import json
from pathlib import Path

from django.core.management.base import BaseCommand
from directory.wordpress_profiles import extract_profile
from .snapshot_wordpress import fetch


class Command(BaseCommand):
    help = "Capture the displayed fields and chamber schedules for doctors in an existing public snapshot."

    def add_arguments(self, parser):
        parser.add_argument("directory")

    def handle(self, directory, **options):
        root = Path(directory)
        source = json.loads((root / "public.json").read_text(encoding="utf-8"))
        profiles = {}
        for doctor in source["doctor"]:
            body, _ = fetch(doctor["link"])
            profiles[str(doctor["id"])] = extract_profile(body.decode("utf-8"))
        path = root / "profiles.json"
        path.write_text(
            json.dumps(profiles, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.stdout.write(f"Captured {len(profiles)} profiles.")
