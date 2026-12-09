from django.db import migrations


def verify_admins(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    User.objects.filter(role='admin').update(email_verified=True)
    User.objects.filter(is_superuser=True).update(email_verified=True)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0002_user_email_verified'),
    ]

    operations = [
        migrations.RunPython(verify_admins, migrations.RunPython.noop),
    ]