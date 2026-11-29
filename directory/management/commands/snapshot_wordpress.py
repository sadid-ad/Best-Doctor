"""Read only public editorial fields from the owner's WordPress website."""

import json
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from django.core.management.base import BaseCommand, CommandError

ORIGIN = "https://bestdoctor.com.bd"
API = ORIGIN + "/wp-json/wp/v2/"
TAXONOMIES = (
    "doctor_specialty",
    "doctor_hospital",
    "doctor_designation",
    "doctor_tag",
    "doctor_city",
)


def fetch(url, limit=6_000_000):
    if urlparse(url).hostname not in ("bestdoctor.com.bd", "www.bestdoctor.com.bd"):
        raise CommandError("External media origin requires separate review.")
    with urlopen(
        Request(url, headers={"User-Agent": "BestDoctor-Owner-Migration/1.0"}),
        timeout=20,
    ) as response:
        if urlparse(response.url).hostname not in (
            "bestdoctor.com.bd",
            "www.bestdoctor.com.bd",
        ):
            raise CommandError("Unexpected redirect from the source site.")
        body = response.read(limit + 1)
        if len(body) > limit:
            raise CommandError("Source exceeded download limit.")
        return body, response.headers


def collection(endpoint, fields):
    rows = []
    page = 1
    while True:
        params = urlencode({"per_page": 100, "page": page, "_fields": fields})
        body, headers = fetch(API + endpoint + "?" + params)
        rows.extend(json.loads(body))
        if page >= int(headers.get("X-WP-TotalPages", "1")):
            return rows
        page += 1


class Command(BaseCommand):
    help = "Save a reviewed public WordPress snapshot and doctor portraits. Performs only HTTP GET."

    def add_arguments(self, parser):
        parser.add_argument("destination")

    def handle(self, destination, **options):
        root = Path(destination)
        root.mkdir(parents=True, exist_ok=True)
        data = {}
        taxonomies = json.loads(fetch(API + "taxonomies")[0])
        for name in TAXONOMIES:
            data[name] = collection(
                taxonomies[name]["rest_base"], "id,slug,name,description,parent"
            )
        base = "id,slug,title,link,content,excerpt,featured_media,modified_gmt"
        for kind in ("doctor", "pages", "posts"):
            fields = base + ("," + ",".join(TAXONOMIES) if kind == "doctor" else "")
            data[kind] = collection(kind, fields)
            self.stdout.write(f"{kind}: {len(data[kind])}")
        media = {}
        for ident in sorted(
            {
                r["featured_media"]
                for k in ("doctor", "pages", "posts")
                for r in data[k]
                if r.get("featured_media")
            }
        ):
            obj = json.loads(
                fetch(API + f"media/{ident}?_fields=id,source_url,alt_text")[0]
            )
            suffix = Path(urlparse(obj["source_url"]).path).suffix.lower()
            if suffix not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            filename = f"wp-{ident}{suffix}"
            (root / filename).write_bytes(fetch(obj["source_url"], 10_000_000)[0])
            media[str(ident)] = dict(obj, filename=filename)
        data["media"] = media
        (root / "public.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self.stdout.write(f"Saved {len(media)} referenced media files.")
