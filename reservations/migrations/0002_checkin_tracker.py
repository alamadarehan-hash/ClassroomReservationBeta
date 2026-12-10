from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('reservations', '0001_initial'),
    ]

    operations = [
        migrations.AddField(model_name='reservation', name='checked_in_at',
                            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='reservation', name='checked_out_at',
                            field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name='reservation', name='checkout_warning_sent',
                            field=models.BooleanField(default=False)),
    ]