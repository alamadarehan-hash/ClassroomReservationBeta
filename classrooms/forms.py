from django import forms
from accounts.forms import BootstrapMixin
from accounts.utils import validate_upload_size
from .models import Building, Classroom, Facility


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


class BuildingForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Building
        fields = ('name',)
        labels = {'name': 'Building name'}

    def clean_name(self):
        name = ' '.join(self.cleaned_data['name'].split())
        if Building.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('A building with this name already exists.')
        return name


class BuildingRoomForm(BootstrapMixin, forms.ModelForm):
    """Add-a-room form used inside a building page (building is fixed). Same fields as the Edit Room page."""
    facilities = forms.ModelMultipleChoiceField(
        queryset=Facility.objects.all(), required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Classroom
        fields = ('room_number', 'room_type', 'capacity', 'status', 'room_image', 'description', 'facilities')
        widgets = {'description': forms.Textarea(attrs={'rows': 3})}
        labels = {'status': 'Availability status', 'room_image': 'Classroom image'}

    def clean_room_image(self):
        return validate_upload_size(self.cleaned_data.get('room_image'), 5)

    def __init__(self, *args, building, **kwargs):
        super().__init__(*args, **kwargs)
        self.building = building
        self.instance.building = building

    def clean_room_number(self):
        n = self.cleaned_data['room_number'].strip()
        if Classroom.objects.filter(building=self.building, room_number__iexact=n).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(f'Room {n} already exists in {self.building}.')
        return n