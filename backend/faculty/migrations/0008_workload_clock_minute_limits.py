from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('faculty', '0007_facultyworkloadpolicy_facultyworkloadoverride')]

    operations = [
        migrations.AddField(
            model_name='facultyworkloadpolicy',
            name='max_daily_minutes',
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='facultyworkloadpolicy',
            name='max_consecutive_minutes',
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='facultyworkloadoverride',
            name='max_daily_minutes',
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='facultyworkloadoverride',
            name='max_consecutive_minutes',
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
    ]
