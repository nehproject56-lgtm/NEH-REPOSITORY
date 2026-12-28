from django.db import migrations, models


def copy_service_names(apps, schema_editor):
    Booking = apps.get_model("bookings", "Booking")
    for booking in Booking.objects.filter(service__isnull=False).select_related("service"):
        booking.service_title = booking.service.title
        booking.save(update_fields=["service_title"])


class Migration(migrations.Migration):
    dependencies = [("bookings", "0001_initial"), ("marketplace", "0002_provider_module")]

    operations = [
        migrations.AddField("booking", "service_title", models.CharField(
            blank=True, editable=False, max_length=120,
            help_text="Copy of the service name, kept if the provider edits or deletes the service")),
        migrations.RunPython(copy_service_names, migrations.RunPython.noop),
    ]
