from django.contrib import admin
from .models import *
from tinymce.widgets import TinyMCE
from django.db import models
from .forms import *


class SlidepackAdmin(admin.ModelAdmin):
    raw_id_fields = ("slideheader_fk",)
    autocomplete_fields = ["slide_fk"]
    search_fields = ["slide__title", "slide__text"]


class SlideAdmin(admin.ModelAdmin):
    form = SlideAdminForm
    ordering = ["title"]
    search_fields = [
        "title",
        "text",
    ]

    formfield_overrides = {
        models.TextField: {"widget": TinyMCE()},
    }


class TimelineSlidepackAdmin(admin.ModelAdmin):
    # list_display = ['routemap', 'loc_no', 'location_fk']
    raw_id_fields = ("slideheader_fk",)
    autocomplete_fields = ["slide"]
    search_fields = ["slide__title"]


class CarouselpackAdmin(admin.ModelAdmin):
    raw_id_fields = ("slideheader_fk",)
    autocomplete_fields = ["slide_fk"]
    search_fields = ["slide__title"]


admin.site.register(TimelineSlideHeader)
admin.site.register(TimelineSlidepack, TimelineSlidepackAdmin)
admin.site.register(SlideHeader)
admin.site.register(Slide, SlideAdmin)
admin.site.register(Slidepack, SlidepackAdmin)
admin.site.register(CarouselHeader)
admin.site.register(Carouselpack, CarouselpackAdmin)
