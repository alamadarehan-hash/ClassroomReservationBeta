import django.db.models.deletion
from django.db import migrations, models


def create_buildings(apps, schema_editor):
    """Turn the old free-text building names into Building rows (keeps existing rooms) and seed Building A-E."""
    Building = apps.get_model('classrooms', 'Building')
    Classroom = apps.get_model('classrooms', 'Classroom')
    for room in Classroom.objects.all():
        name = (room.building_name or '').strip() or 'Unassigned'
        room.building, _ = Building.objects.get_or_create(name=name)
        room.save(update_fields=['building'])
    for letter in 'ABCDE':
        Building.objects.get_or_create(name=f'Building {letter}')


class Migration(migrations.Migration):

    dependencies = [
        ('classrooms', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Building',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100, unique=True)),
            ],
            options={'ordering': ['name']},
        ),
        migrations.RemoveConstraint(model_name='classroom', name='unique_room_per_building'),
        migrations.RemoveIndex(model_name='classroom', name='classrooms__buildin_3f8939_idx'),
        migrations.RenameField(model_name='classroom', old_name='building', new_name='building_name'),
        migrations.AlterModelOptions(name='classroom', options={'ordering': ['room_number']}),
        migrations.AddField(
            model_name='classroom',
            name='building',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='rooms', to='classrooms.building'),
        ),
        migrations.RunPython(create_buildings, migrations.RunPython.noop),
        migrations.RemoveField(model_name='classroom', name='building_name'),
        migrations.AlterField(
            model_name='classroom',
            name='building',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                    related_name='rooms', to='classrooms.building'),
        ),
        migrations.AlterModelOptions(name='classroom', options={'ordering': ['building', 'room_number']}),
        migrations.AddConstraint(
            model_name='classroom',
            constraint=models.UniqueConstraint(fields=('building', 'room_number'), name='unique_room_per_building'),
        ),
        migrations.AddIndex(
            model_name='classroom',
            index=models.Index(fields=['building'], name='classrooms__buildin_91b698_idx'),
        ),
    ]