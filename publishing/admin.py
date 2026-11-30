from django.contrib import admin
from .models import Article, Category, Contact, NavigationLink, Setting, Subscriber


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "published", "updated")
    list_filter = ("kind", "published", "category")
    search_fields = ("name", "name_bn", "slug", "body")


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "subject", "created")
    search_fields = ("name", "email", "subject", "message")
    readonly_fields = ("name", "email", "phone", "subject", "message", "created")


admin.site.register([Category, Subscriber, Setting, NavigationLink])
