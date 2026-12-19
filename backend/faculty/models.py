from django.db import models
from accounts.models import User
from institutions.models import Department
import uuid

class Faculty(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='faculty_profile', null=True, blank=True)
    name = models.CharField(max_length=255, blank=True, default='')
    email = models.EmailField(blank=True, null=True)
    employee_code = models.CharField(max_length=50, unique=True, null=True, blank=True)
    initials = models.CharField(max_length=10, blank=True, default='')
    department = models.ForeignKey(Department, on_delete=models.CASCADE, related_name='faculties')
    active = models.BooleanField(default=True)
    max_daily_periods = models.PositiveIntegerField(default=4)
    max_weekly_periods = models.PositiveIntegerField(default=16)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        name=f'{self.user.first_name} {self.user.last_name}'.strip() if self.user else ''
        return f"{name or self.initials or self.employee_code} ({self.initials})"

class FacultyWorkloadPolicy(models.Model):
    """Institution workload limits in clock minutes; legacy period fields remain for audit."""
    max_daily_periods = models.PositiveSmallIntegerField(default=4)
    max_consecutive_periods = models.PositiveSmallIntegerField(default=2)
    max_daily_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    max_consecutive_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'faculty workload policy'

class FacultyWorkloadOverride(models.Model):
    faculty = models.OneToOneField(Faculty, on_delete=models.CASCADE, related_name='workload_override')
    enabled = models.BooleanField(default=True)
    max_daily_periods = models.PositiveSmallIntegerField()
    max_consecutive_periods = models.PositiveSmallIntegerField()
    max_daily_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    max_consecutive_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('faculty__name', 'faculty__initials')


class FacultyWorkloadOverrideRequest(models.Model):
    """Auditable, draft-version/day-scoped exception to the 300-minute cap."""
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        REVOKED = 'REVOKED', 'Revoked'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    faculty = models.ForeignKey(Faculty, on_delete=models.PROTECT, related_name='workload_override_requests')
    version = models.ForeignKey('scheduling.TimetableVersion', on_delete=models.PROTECT, related_name='faculty_workload_overrides')
    weekday = models.PositiveSmallIntegerField(choices=[(0, 'Monday'), (1, 'Tuesday'), (2, 'Wednesday'), (3, 'Thursday'), (4, 'Friday')])
    normal_daily_limit_minutes = models.PositiveSmallIntegerField(default=300, editable=False)
    requested_daily_limit_minutes = models.PositiveSmallIntegerField()
    justification = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='requested_faculty_workload_overrides')
    decided_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.PROTECT, related_name='decided_faculty_workload_overrides')
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_remarks = models.TextField(blank=True)
    schedule_fingerprint = models.CharField(max_length=64)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-requested_at',)
        indexes = [models.Index(fields=('version', 'weekday', 'status'), name='fac_wlo_ver_day_status_idx'),
                   models.Index(fields=('faculty', 'version', 'weekday'), name='fac_wlo_fac_ver_day_idx')]
        constraints = [
            models.CheckConstraint(condition=models.Q(weekday__gte=0, weekday__lte=4), name='fac_wlo_weekday_workdays'),
            models.CheckConstraint(condition=models.Q(normal_daily_limit_minutes=300), name='fac_wlo_normal_limit_300'),
            models.CheckConstraint(condition=models.Q(requested_daily_limit_minutes__gt=300, requested_daily_limit_minutes__lte=360), name='fac_wlo_requested_limit_range'),
            models.UniqueConstraint(fields=('faculty', 'version', 'weekday'), condition=models.Q(status='PENDING'), name='fac_wlo_one_pending_scope'),
            models.UniqueConstraint(fields=('faculty', 'version', 'weekday'), condition=models.Q(status='APPROVED'), name='fac_wlo_one_approved_scope'),
        ]


class FacultyWorkloadOverrideEvent(models.Model):
    """Append-only record of every override-request state transition."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.ForeignKey(FacultyWorkloadOverrideRequest, on_delete=models.PROTECT, related_name='events')
    from_status = models.CharField(max_length=10, choices=FacultyWorkloadOverrideRequest.Status.choices, blank=True)
    to_status = models.CharField(max_length=10, choices=FacultyWorkloadOverrideRequest.Status.choices)
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name='faculty_workload_override_events')
    remarks = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('created_at', 'id')
        indexes = [models.Index(fields=('request', 'created_at'), name='fac_wlo_event_req_time_idx')]

    def save(self, *args, **kwargs):
        if self.pk and type(self).objects.filter(pk=self.pk).exists():
            raise ValueError('Workload override events are append-only.')
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError('Workload override events are append-only.')

class FacultyAvailability(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, related_name='availabilities')
    weekday = models.PositiveIntegerField(choices=[(0, 'Monday'), (1, 'Tuesday'), (2, 'Wednesday'), (3, 'Thursday'), (4, 'Friday'), (5, 'Saturday'), (6, 'Sunday')])
    time_slot = models.ForeignKey('common.TimeSlot', on_delete=models.CASCADE)
    is_available = models.BooleanField(default=True)
    preference_weight = models.IntegerField(default=0)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('faculty', 'weekday', 'time_slot')

    def __str__(self):
        return f"{self.faculty.initials} - Day {self.weekday} - Slot {self.time_slot.label}"

class CourseOfferingFaculty(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    course_offering = models.ForeignKey('academics.CourseOffering', on_delete=models.CASCADE, related_name='faculties')
    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, related_name='course_offerings')
    role = models.CharField(max_length=50, default='PRIMARY')
    priority = models.IntegerField(default=1)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('course_offering', 'faculty')

    def __str__(self):
        return f"{self.faculty.initials} for {self.course_offering}"

class FacultyArrangement(models.Model):
    class Status(models.TextChoices):
        ASSIGNED='ASSIGNED'; COMPLETED='COMPLETED'; CANCELLED='CANCELLED'
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    schedule_entry=models.ForeignKey('scheduling.ScheduleEntry',on_delete=models.PROTECT,related_name='arrangements')
    arrangement_date=models.DateField()
    absent_faculty=models.ForeignKey(Faculty,on_delete=models.PROTECT,related_name='absence_arrangements')
    substitute_faculty=models.ForeignKey(Faculty,on_delete=models.PROTECT,related_name='substitute_arrangements')
    reason=models.TextField(blank=True)
    status=models.CharField(max_length=20,choices=Status.choices,default=Status.ASSIGNED)
    created_by=models.ForeignKey(User,on_delete=models.PROTECT,related_name='created_faculty_arrangements')
    created_at=models.DateTimeField(auto_now_add=True); updated_at=models.DateTimeField(auto_now=True); completed_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=['schedule_entry','arrangement_date'],name='unique_arrangement_entry_date')]
        indexes=[models.Index(fields=['arrangement_date','status']),models.Index(fields=['absent_faculty','arrangement_date']),models.Index(fields=['substitute_faculty','arrangement_date'])]

class ArrangementAttendanceEvidence(models.Model):
    id=models.UUIDField(primary_key=True,default=uuid.uuid4,editable=False)
    arrangement=models.ForeignKey(FacultyArrangement,on_delete=models.PROTECT,related_name='evidence')
    file=models.FileField(upload_to='private/arrangement-evidence/%Y/%m/')
    uploaded_by=models.ForeignKey(User,on_delete=models.PROTECT,related_name='uploaded_arrangement_evidence')
    uploaded_at=models.DateTimeField(auto_now_add=True)
    original_filename=models.CharField(max_length=255); mime_type=models.CharField(max_length=100); file_size=models.PositiveIntegerField()
