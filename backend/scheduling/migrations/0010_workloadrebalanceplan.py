import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('scheduling', '0009_temporaryscheduleplan_published_impact'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkloadRebalancePlan',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('status', models.CharField(choices=[('DRAFT', 'Draft'), ('APPROVED', 'Approved'), ('APPLIED', 'Applied'), ('ROLLED_BACK', 'Rolled back'), ('REJECTED', 'Rejected')], default='DRAFT', max_length=16)),
                ('input_config', models.JSONField(default=dict)),
                ('analysis', models.JSONField(default=dict)),
                ('scenarios', models.JSONField(default=list)),
                ('selected_scenario_id', models.CharField(blank=True, max_length=80)),
                ('before_snapshot', models.JSONField(default=list)),
                ('after_snapshot', models.JSONField(default=list)),
                ('preflight_result', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('approved_at', models.DateTimeField(blank=True, null=True)),
                ('applied_at', models.DateTimeField(blank=True, null=True)),
                ('rolled_back_at', models.DateTimeField(blank=True, null=True)),
                ('approved_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='approved_workload_rebalance_plans', to=settings.AUTH_USER_MODEL)),
                ('applied_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='applied_workload_rebalance_plans', to=settings.AUTH_USER_MODEL)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='created_workload_rebalance_plans', to=settings.AUTH_USER_MODEL)),
                ('rolled_back_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='rolled_back_workload_rebalance_plans', to=settings.AUTH_USER_MODEL)),
                ('source_version', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='workload_rebalance_plans', to='scheduling.timetableversion')),
                ('timetable', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='workload_rebalance_plans', to='scheduling.timetable')),
            ],
        ),
    ]
