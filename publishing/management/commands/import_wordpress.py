from urllib.parse import unquote
from defusedxml import ElementTree
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.html import strip_tags
from django.utils.text import slugify
from publishing.models import Article


class Command(BaseCommand):
    help = "Import WordPress WXR pages and posts as editable drafts."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, file, dry_run, **options):
        tree = ElementTree.parse(file)
        count = skipped = 0
        for item in tree.findall("./channel/item"):
            kind = item.findtext("{*}post_type")
            if kind not in ("page", "post"):
                skipped += 1
                continue
            title = item.findtext("title") or ""
            slug = unquote(
                item.findtext("{*}post_name") or slugify(title, allow_unicode=True)
            )
            if not title or not slug:
                raise CommandError("Encountered a page without a title or slug.")
            body = strip_tags(
                item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
            )
            obj, _ = Article.objects.get_or_create(slug=slug, defaults={"name": title})
            obj.name, obj.body = title, body
            obj.kind = "pages" if kind == "page" else "blog"
            obj.published = False
            obj.full_clean(exclude=["body"] if not body else [])
            obj.save()
            count += 1
        transaction.set_rollback(dry_run)
        self.stdout.write(
            f"Imported {count} drafts. Skipped {skipped} unsupported items. Dry run: {dry_run}"
        )
