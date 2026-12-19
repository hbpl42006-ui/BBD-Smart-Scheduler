import uuid
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('faculty', '0008_workload_clock_minute_limits'),
        ('scheduling', '0010_workloadrebalanceplan'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='FacultyWorkloadOverrideRequest',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('weekday', models.PositiveSmallIntegerField(choices=[(0, 'Monday'), (1, 'Tuesday'), (2, 'Wednesday'), (3, 'Thursday'), (4, 'Friday')])),
                ('normal_daily_limit_minutes', models.PositiveSmallIntegerField(default=300, editable=False)),
                ('requested_daily_limit_minutes', models.PositiveSmallIntegerField()),
                ('justification', models.TextField()),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('REVOKED', 'Revoked')], default='PENDING', max_length=10)),
                ('requested_at', models.DateTimeField(auto_now_add=True)),
                ('decided_at', models.DateTimeField(blank=True, null=True)),
                ('decision_remarks', models.TextField(blank=True)),
                ('schedule_fingerprint', models.CharField(max_length=64)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('decided_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='decided_faculty_workload_overrides', to=settings.AUTH_USER_MODEL)),
                ('faculty', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='workload_override_requests', to='faculty.faculty')),
                ('requested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='requested_faculty_workload_overrides', to=settings.AUTH_USER_MODEL)),
                ('version', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='faculty_workload_overrides', to='scheduling.timetableversion')),
            ],
            options={'ordering': ('-requested_at',)},
        ),
        migrations.CreateModel(
            name='FacultyWorkloadOverrideEvent',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('from_status', models.CharField(blank=True, choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('REVOKED', 'Revoked')], max_length=10)),
                ('to_status', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('REVOKED', 'Revoked')], max_length=10)),
                ('remarks', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='faculty_workload_override_events', to=settings.AUTH_USER_MODEL)),
                ('request', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='events', to='faculty.facultyworkloadoverriderequest')),
            ],
            options={'ordering': ('created_at', 'id')},
        ),
        migrations.AddConstraint(model_name='facultyworkloadoverriderequest', constraint=models.CheckConstraint(condition=models.Q(('weekday__gte', 0), ('weekday__lte', 4)), name='fac_wlo_weekday_workdays')),
        migrations.AddConstraint(model_name='facultyworkloadoverriderequest', constraint=models.CheckConstraint(condition=models.Q(('normal_daily_limit_minutes', 300)), name='fac_wlo_normal_limit_300')),
        migrations.AddConstraint(model_name='facultyworkloadoverriderequest', constraint=models.CheckConstraint(condition=models.Q(('requested_daily_limit_minutes__gt', 300), ('requested_daily_limit_minutes__lte', 360)), name='fac_wlo_requested_limit_range')),
        migrations.AddConstraint(model_name='facultyworkloadoverriderequest', constraint=models.UniqueConstraint(condition=models.Q(('status', 'PENDING')), fields=('faculty', 'version', 'weekday'), name='fac_wlo_one_pending_scope')),
        migrations.AddConstraint(model_name='facultyworkloadoverriderequest', constraint=models.UniqueConstraint(condition=models.Q(('status', 'APPROVED')), fields=('faculty', 'version', 'weekday'), name='fac_wlo_one_approved_scope')),
        migrations.AddIndex(model_name='facultyworkloadoverriderequest', index=models.Index(fields=['version', 'weekday', 'status'], name='fac_wlo_ver_day_status_idx')),
        migrations.AddIndex(model_name='facultyworkloadoverriderequest', index=models.Index(fields=['faculty', 'version', 'weekday'], name='fac_wlo_fac_ver_day_idx')),
        migrations.AddIndex(model_name='facultyworkloadoverrideevent', index=models.Index(fields=['request', 'created_at'], name='fac_wlo_event_req_time_idx')),
    ]
