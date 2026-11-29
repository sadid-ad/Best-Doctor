from django.contrib import admin
from .models import Article, Category, Contact, Subscriber, Setting, NavigationLink

admin.site.register([Article, Category, Contact, Subscriber, Setting, NavigationLink])
