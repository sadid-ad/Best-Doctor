from django.conf import settings
from django.db import models
from django.core.validators import RegexValidator
from directory.models import Named, Specialty


class Category(Named):
    pass


class Article(Named):
    kind = models.CharField(
        max_length=10,
        choices=[(x, x.title()) for x in ("blog", "services", "pages", "faq")],
    )
    category = models.ForeignKey(
        Category, on_delete=models.SET_NULL, null=True, blank=True
    )
    specialty = models.ForeignKey(
        Specialty, on_delete=models.SET_NULL, null=True, blank=True
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    tags = models.CharField(max_length=250, blank=True)
    image = models.ImageField(upload_to="articles/", blank=True)
    body = models.TextField()
    description = models.TextField(blank=True)
    published = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)


class Contact(models.Model):
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=32, blank=True)
    subject = models.CharField(max_length=200)
    message = models.TextField()
    created = models.DateTimeField(auto_now_add=True)


class Subscriber(models.Model):
    email = models.EmailField(unique=True)
    active = models.BooleanField(default=False)


class Setting(models.Model):
    key = models.SlugField(unique=True)
    value = models.TextField()


class NavigationLink(models.Model):
    label = models.CharField(max_length=100)
    path = models.CharField(
        max_length=300,
        validators=[
            RegexValidator(
                r"^/(?!/)[^\\\s]*$", "Use an internal path beginning with one slash."
            )
        ],
    )
    position = models.PositiveSmallIntegerField(default=0)
    placement = models.CharField(
        max_length=10, choices=[("header", "Header"), ("footer", "Footer")]
    )
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["placement", "position", "pk"]

    def __str__(self):
        return self.label
