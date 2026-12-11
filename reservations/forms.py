from django import forms
from django.utils import timezone

from accounts.forms import BootstrapMixin
from classrooms.models import Building, Classroom
from .models import PURPOSES, REJECTION_REASONS, Reservation, min_participants_for
from .services import S, validate_slot

DATE = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


def _widgets():
    return {
        'reservation_date': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        'start_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
        'end_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
        'additional_notes': forms.Textarea(attrs={'rows': 3}),
    }


class ReservationForm(BootstrapMixin, forms.ModelForm):
    # Step 1 of the picker: only used to show that building's rooms; the room itself is `classroom`.
    building = forms.ModelChoiceField(queryset=Building.objects.none(), required=False, empty_label='— Select an option —')
    purpose = forms.ChoiceField(label='Purpose of reservation',
                                choices=[('', '— Select a purpose —')] + [(p, p) for p in PURPOSES])

    class Meta:
        model = Reservation
        fields = ('classroom', 'reservation_date', 'start_time', 'end_time', 'purpose', 'participants', 'additional_notes')
        widgets = {**_widgets(), 'classroom': forms.HiddenInput()}
        labels = {'classroom': 'Classroom', 'purpose': 'Purpose of reservation'}

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        self.fields['building'].queryset = Building.objects.all()
        self.fields['building'].label = 'Select building'
        self.fields['classroom'].queryset = Classroom.objects.filter(status=Classroom.Status.AVAILABLE)
        self.fields['classroom'].label_from_instance = lambda r: f'Room {r.room_number} – {r.building} (cap. {r.capacity})'
        self.fields['reservation_date'].widget.attrs['min'] = timezone.localdate().isoformat()
        self.min_participants = min_participants_for(user)
        self.fields['participants'].widget.attrs['min'] = self.min_participants      # students: at least 5
        if self.min_participants > 1:
            self.fields['participants'].help_text = f'Students must reserve for at least {self.min_participants} people.'

    def clean(self):
        c = super().clean()
        if all(c.get(k) is not None for k in ('classroom', 'reservation_date', 'start_time', 'end_time', 'participants')):
            validate_slot(classroom=c['classroom'], date=c['reservation_date'], start=c['start_time'],
                          end=c['end_time'], participants=c['participants'], user=self.user)
        if c.get('building') and c.get('classroom') and c['classroom'].building_id != c['building'].pk:
            self.add_error('classroom', 'The selected room does not belong to the selected building.')
        return c


class AdminReservationForm(BootstrapMixin, forms.ModelForm):
    rejection_reason = forms.ChoiceField(required=False, label='Rejection reason')

    class Meta:
        model = Reservation
        fields = ('classroom', 'reservation_date', 'start_time', 'end_time', 'purpose',
                  'participants', 'additional_notes', 'status', 'rejection_reason')
        widgets = _widgets()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        choices = [('', '— Select a reason —')] + [(r, r) for r in REJECTION_REASONS]
        old = self.instance.rejection_reason if self.instance and self.instance.pk else ''
        if old and old not in REJECTION_REASONS:          # keep reasons written before the dropdown existed
            choices.append((old, old))
        self.fields['rejection_reason'].choices = choices

    def clean(self):
        c = super().clean()
        if all(c.get(k) is not None for k in ('classroom', 'reservation_date', 'start_time', 'end_time', 'participants')):
            status = c.get('status')
            if status in (S.REJECTED, S.CANCELLED):
                if c['end_time'] <= c['start_time']:
                    self.add_error('end_time', 'End time must be later than the start time.')
            else:
                validate_slot(classroom=c['classroom'], date=c['reservation_date'], start=c['start_time'],
                              end=c['end_time'], participants=c['participants'], exclude_pk=self.instance.pk,
                              statuses=(S.PENDING, S.APPROVED) if status == S.PENDING else (S.APPROVED,),
                              allow_past=True, check_room_status=False)
            if status == S.REJECTED and not c.get('rejection_reason'):
                self.add_error('rejection_reason', 'A rejection reason is required.')
        return c