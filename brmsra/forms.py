from django import forms
from .models import *


class BRMPlansSelect(forms.ModelForm):

    class Meta:
        model = BRMPlans
        fields = ("archivenumber", "location", "description")
        labels = {
            "archivenumber": "Reference",
            "location": "Location",
            "description": "Description",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["archivenumber"].required = (
            False  # For this form override the model mandatory status
        )


class BRMPhotosSelect(forms.ModelForm):
    location_name = forms.CharField(label="Location", required=False)

    class Meta:
        model = BRMPhotos
        fields = ("reference_number", "location_name", "photographer")
        labels = {
            "reference_number": "Reference",
            "photographer": "Photographer",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["reference_number"].required = (
            False  # For this form override the model mandatory status
        )