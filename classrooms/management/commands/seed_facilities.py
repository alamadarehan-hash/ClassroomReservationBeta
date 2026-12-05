from django.core.management.base import BaseCommand
from classrooms.models import Facility

NAMES = ['Projector', 'Whiteboard', 'Air Conditioning', 'Computer Units', 'Sound System', 'Internet Access']


class Command(BaseCommand):
    help = 'Create the default facility list'

    def handle(self, *args, **options):
        for n in NAMES:
            Facility.objects.get_or_create(name=n)
        self.stdout.write(self.style.SUCCESS('Facilities ready.'))