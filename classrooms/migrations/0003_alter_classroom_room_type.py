from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('classrooms', '0002_building'),
    ]

    operations = [
        migrations.AlterField(
            model_name='classroom',
            name='room_type',
            field=models.CharField(
                choices=[('lecture', 'Lecture Room'), ('computer_lab', 'Computer Laboratory'),
                         ('science_lab', 'Science Laboratory'), ('discussion', 'Discussion Room'),
                         ('studio', 'Studio Room'), ('multimedia', 'Multimedia Room'),
                         ('conference', 'Conference Room')],
                default='lecture', max_length=20),
        ),
    ]