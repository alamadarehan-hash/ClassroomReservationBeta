from django.core.validators import MinValueValidator
from django.db import models
from config.ids import ReuseFreeIdMixin


class Facility(models.Model):
    name = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'facilities'

    def __str__(self):
        return self.name


class Building(models.Model):
    name = models.CharField(max_length=100, unique=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Classroom(ReuseFreeIdMixin, models.Model):
    class RoomType(models.TextChoices):
        LECTURE = 'lecture', 'Lecture Room'
        COMPUTER = 'computer_lab', 'Computer Laboratory'
        SCIENCE = 'science_lab', 'Science Laboratory'
        DISCUSSION = 'discussion', 'Discussion Room'
        MULTIMEDIA = 'multimedia', 'Multimedia Room'
        CONFERENCE = 'conference', 'Conference Room'

    class Status(models.TextChoices):
        AVAILABLE = 'available', 'Available'
        UNAVAILABLE = 'unavailable', 'Unavailable'
        MAINTENANCE = 'maintenance', 'Under Maintenance'

    room_number = models.CharField(max_length=20)
    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name='rooms')
    room_type = models.CharField(max_length=20, choices=RoomType.choices, default=RoomType.LECTURE)
    capacity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    description = models.TextField(blank=True)
    facilities = models.ManyToManyField(Facility, blank=True, related_name='classrooms')
    room_image = models.ImageField(upload_to='classrooms/', blank=True, null=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.AVAILABLE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['building', 'room_number']
        constraints = [
            models.UniqueConstraint(fields=['building', 'room_number'], name='unique_room_per_building'),
            models.CheckConstraint(condition=models.Q(capacity__gt=0), name='room_capacity_positive'),
        ]
        indexes = [models.Index(fields=['status']), models.Index(fields=['building'])]

    def __str__(self):
        return f'Room {self.room_number} – {self.building}'