import django.db.models.deletion
from django.db import migrations, models

import marketplace.models


def old_values_to_new(apps, schema_editor):
    """Approved providers become Verified, the rest wait. Busy / Offline become Unavailable."""
    ProviderProfile = apps.get_model("marketplace", "ProviderProfile")
    ProviderProfile.objects.filter(is_approved=True).update(status="verified")
    ProviderProfile.objects.filter(availability__in=["busy", "offline"]).update(availability="unavailable")


def new_values_to_old(apps, schema_editor):
    ProviderProfile = apps.get_model("marketplace", "ProviderProfile")
    ProviderProfile.objects.filter(status="verified").update(is_approved=True, is_verified=True)
    ProviderProfile.objects.filter(availability="unavailable").update(availability="offline")


class Migration(migrations.Migration):
    dependencies = [("marketplace", "0001_initial")]

    operations = [
        migrations.AddField("providerprofile", "status", models.CharField(
            choices=[("pending", "Pending Verification"), ("verified", "Verified"), ("rejected", "Rejected"), ("suspended", "Suspended")],
            default="pending", help_text="Only Verified providers get the badge and are shown to customers", max_length=20)),
        migrations.AddField("providerprofile", "status_note", models.CharField(
            blank=True, help_text="Message shown to the provider, e.g. why the account was rejected", max_length=255)),
        migrations.AddField("providerprofile", "skills", models.TextField(blank=True, verbose_name="skills and experience")),
        migrations.AlterField("providerprofile", "description", models.TextField(blank=True, verbose_name="short biography")),
        migrations.AlterField("providerprofile", "availability", models.CharField(
            choices=[("available", "Available"), ("unavailable", "Unavailable")], default="available", max_length=20)),
        migrations.RunPython(old_values_to_new, new_values_to_old),
        migrations.RemoveField("providerprofile", "is_approved"),
        migrations.RemoveField("providerprofile", "is_verified"),
        migrations.AddField("providerservice", "image", models.ImageField(blank=True, null=True, upload_to="services/")),
        migrations.CreateModel(
            name="ProviderDocument",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("document_type", models.CharField(choices=[("nid", "National ID (NID)"), ("license", "Professional license"), ("certificate", "Certificate")], max_length=20)),
                ("title", models.CharField(blank=True, max_length=120)),
                ("file", models.FileField(storage=marketplace.models.private_storage, upload_to=marketplace.models.document_path)),
                ("status", models.CharField(choices=[("pending", "Waiting for approval"), ("approved", "Approved"), ("rejected", "Rejected"), ("replaced", "Replaced by newer file")], default="pending", max_length=20)),
                ("admin_note", models.CharField(blank=True, help_text="Shown to the provider, e.g. 'Photo is not clear'", max_length=255)),
                ("uploaded_at", models.DateTimeField(auto_now_add=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("provider", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="documents", to="marketplace.providerprofile")),
                ("replaces", models.ForeignKey(blank=True, help_text="The approved document this file will replace after approval", null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="replacements", to="marketplace.providerdocument")),
            ],
            options={"ordering": ["-uploaded_at"]},
        ),
    ]
