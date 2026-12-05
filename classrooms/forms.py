from django import forms
from accounts.forms import BootstrapMixin
from accounts.utils import validate_upload_size
from .models import Classroom, Facility


class ClassroomForm(BootstrapMixin, forms.ModelForm):
    facilities = forms.ModelMultipleChoiceField(
        queryset=Facility.objects.all(), required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Classroom
        fields = ('room_number', 'building', 'room_type', 'capacity', 'status',
                  'description', 'facilities', 'room_image')
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}
        labels = {'status': 'Availability status', 'room_image': 'Classroom image'}

    def clean_room_image(self):
        return validate_upload_size(self.cleaned_data.get('room_image'), 5)