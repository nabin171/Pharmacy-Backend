from django.contrib import admin
from .models import Category, Medicine, Batch

admin.site.register([Category, Medicine, Batch])