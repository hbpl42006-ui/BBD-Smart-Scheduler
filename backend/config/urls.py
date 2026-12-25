"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView
from common.api import import_data, room_import_template, faculty_import, course_import, faculty_course_mapping_import, faculty_availability_template, course_offering_import, course_offering_import_template
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from common.api import *
from scheduling.views import TimetableList,TimetableDetail,VersionList,EntryList,EntryDetail,ValidateVersion,ValidateEntry,EntryLock,EntryUnlock,SectionTimetable,FacultyTimetable,MyFacultyTimetable,FacultyWeeklyTimetable,RoomAllocation,AvailableRooms,VersionLifecycle,VersionAudit,ApprovalQueue,VersionReview,CreateDraft,VersionCompare,SourceReservationView
from scheduling.generation_views import GenerationPreflight,GenerationRunList,GenerationRunDetail,GenerationApply,GenerationApplyValidation,GenerationRunRevalidation,WorkloadRebalancePlanList,WorkloadRebalancePlanDetail,WorkloadRebalancePlanAction
from scheduling.import_views import TimetableImportView,TimetableImportTemplateView
from scheduling.section_timetables import SectionTimetableList,SectionTimetableDetail,SectionCoordinatorUpdate,SectionTimetablePdf
from scheduling.timetable_book import AllSectionTimetablesPdf
from scheduling.faculty_book import AllFacultyTimetablesPdf
from scheduling.training_schedules import TrainingSchedules, TrainingSchedulePdf, TrainingSectionTimetablesPdf
from notifications.views import NotificationList,NotificationUnreadCount,NotificationRead,NotificationMarkAllRead,NotificationPreferences,WhatsAppWebhook
from reports.views import FacultyWorkloadView,FacultyWorkloadOptionsView,RoomUtilizationView,SectionTimetableReportView,SectionTimetableVisualView,SectionTimetableOptionsView,FacultyTimetableReportView,FacultyTimetableVisualView,FacultyTimetableOptionsView,RoomTimetableView,RoomTimetableVisualView,RoomTimetableOptionsView,CourseAllocationView,CourseAllocationVisualView,CourseAllocationOptionsView,UnscheduledView,ConflictsView,VersionActivityView,AnalyticsView,FreeRoomsView,FacultyArrangementsView,HealthView
from faculty.arrangement_views import ArrangementView,ArrangementBulkView,ArrangementReassignView,ArrangementCancelView,AvailableFacultyView,AvailabilityMatrixView,AffectedClassesView,ArrangementSummaryView,ArrangementEvidenceView,ReceivedArrangementAttendanceView,MyArrangementClassesView
from faculty.workload_views import FacultyWorkloadPolicyView, FacultyWorkloadOverrideView
from faculty.workload_override_views import FacultyWorkloadOverrideList, FacultyWorkloadOverrideDetail
from scheduling.temporary_views import TemporaryPlanList, TemporaryPlanDetail, TemporaryPlanBlocks, TemporaryPlanBlockDetail, TemporaryPlanOptions, TemporarySectionOptions, TemporarySlotOptions, TemporaryRoomOptions, TemporaryFacultyOptions, TemporaryPlanReview
from academics.reconciliation_views import CourseOfferingReconciliationReport, CourseOfferingReconciliationPlans, CourseOfferingReconciliationPlanAction
from academics.versioned_requirement_views import (VersionedRequirementPlans, VersionedRequirementPlanAction,
    VersionSectionMappingReviews, VersionSectionMappingAction, EffectiveRequirementView, AcademicRequirementHistory, AcademicMappingHistory)

router = DefaultRouter()
for prefix, cls in [('institutions',InstitutionViewSet),('departments',DepartmentViewSet),('programs',ProgramViewSet),('academic-sessions',AcademicSessionViewSet),('semesters',SemesterViewSet),('sections',SectionViewSet),('courses',CourseViewSet),('course-offerings',CourseOfferingViewSet),('faculty',FacultyViewSet),('faculty-availability',FacultyAvailabilityViewSet),('rooms',RoomViewSet),('room-availability',RoomAvailabilityViewSet),('time-slot-templates',TimeSlotTemplateViewSet),('time-slots',TimeSlotViewSet)]: router.register(prefix, cls)
router.register('room-availabilities', RoomAvailabilityViewSet, basename='roomavailabilities')
urlpatterns = [path('admin/', admin.site.urls), path('api/schema/', SpectacularAPIView.as_view(), name='schema'), path('api/docs/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'), path('api/auth/login/', LoginView.as_view()), path('api/auth/refresh/', TokenRefreshView.as_view()), path('api/auth/me/', me), path('api/auth/change-password/', change_password), path('api/dashboard/summary/', dashboard_summary), path('api/course-offerings/course-options/', course_options), path('api/', include(router.urls))]
urlpatterns += [path('api/imports/rooms/template/', room_import_template)]
urlpatterns += [path('api/imports/course-offerings/template/', course_offering_import_template),path('api/imports/course-offerings/<str:action>/', course_offering_import)]
urlpatterns += [path('api/faculty/import/', faculty_import),path('api/faculty/import-template/', faculty_import),path('api/courses/import/', course_import),path('api/courses/import-template/', course_import),path('api/faculty-course-mappings/import/', faculty_course_mapping_import),path('api/faculty-course-mappings/import-template/', faculty_course_mapping_import)]
for _kind in ('faculty','courses','course-offerings','sections','rooms'):
    urlpatterns += [path(f'api/imports/{_kind}/<str:action>/', import_data)]
urlpatterns += [path('api/imports/faculty-availability/template/', faculty_availability_template)]
urlpatterns += [path('api/imports/faculty-availability/<str:action>/', import_data)]
urlpatterns += [path('api/me/faculty-timetable/',MyFacultyTimetable.as_view()),path('api/faculty-workload/me/',FacultyWeeklyTimetable.as_view()),path('api/faculty-workload/',FacultyWeeklyTimetable.as_view()),path('api/faculty-workload/<uuid:faculty_id>/',FacultyWeeklyTimetable.as_view()),path('api/timetables/',TimetableList.as_view()),path('api/timetables/<uuid:timetable_id>/versions/',VersionList.as_view()),path('api/versions/<uuid:version_id>/entries/',EntryList.as_view()),path('api/versions/<uuid:version_id>/entries/<uuid:entry_id>/',EntryDetail.as_view()),path('api/versions/<uuid:version_id>/validate/',ValidateVersion.as_view()),path('api/versions/<uuid:version_id>/validate-entry/',ValidateEntry.as_view()),path('api/versions/<uuid:version_id>/section-timetable/',SectionTimetable.as_view()),path('api/versions/<uuid:version_id>/faculty-timetable/',FacultyTimetable.as_view()),path('api/versions/<uuid:version_id>/room-allocation/',RoomAllocation.as_view()),path('api/versions/<uuid:version_id>/available-rooms/',AvailableRooms.as_view()),path('api/entries/<uuid:entry_id>/lock/',EntryLock.as_view()),path('api/entries/<uuid:entry_id>/unlock/',EntryUnlock.as_view())]
urlpatterns += [path('api/versions/<uuid:version_id>/source-reservations/',SourceReservationView.as_view()),path('api/versions/<uuid:version_id>/source-reservations/<str:action>/',SourceReservationView.as_view())]
urlpatterns += [path('api/timetables/<uuid:timetable_id>/',TimetableDetail.as_view())]
urlpatterns += [path('api/versions/<uuid:version_id>/generation-preflight/',GenerationPreflight.as_view()),path('api/versions/<uuid:version_id>/generation-runs/',GenerationRunList.as_view()),path('api/generation-runs/<uuid:run_id>/',GenerationRunDetail.as_view()),path('api/generation-runs/<uuid:run_id>/validate-apply/',GenerationApplyValidation.as_view()),path('api/generation-runs/<uuid:run_id>/revalidate/',GenerationRunRevalidation.as_view()),path('api/generation-runs/<uuid:run_id>/apply/',GenerationApply.as_view())]
urlpatterns += [path('api/versions/<uuid:version_id>/workload-rebalance-plans/',WorkloadRebalancePlanList.as_view()),path('api/workload-rebalance-plans/<uuid:plan_id>/',WorkloadRebalancePlanDetail.as_view()),path('api/workload-rebalance-plans/<uuid:plan_id>/<str:action>/',WorkloadRebalancePlanAction.as_view())]
urlpatterns += [path('api/versions/<uuid:version_id>/imports/timetable/template/',TimetableImportTemplateView.as_view()),path('api/versions/<uuid:version_id>/imports/timetable/<str:action>/',TimetableImportView.as_view())]
urlpatterns += [path('api/section-timetables/all-pdf/',AllSectionTimetablesPdf.as_view()),path('api/faculty-timetables/all-pdf/',AllFacultyTimetablesPdf.as_view()),path('api/section-timetables/',SectionTimetableList.as_view()),path('api/sections/<uuid:section_id>/timetable/',SectionTimetableDetail.as_view()),path('api/sections/<uuid:section_id>/coordinator/',SectionCoordinatorUpdate.as_view()),path('api/sections/<uuid:section_id>/timetable/pdf/',SectionTimetablePdf.as_view())]
urlpatterns += [path('api/versions/<uuid:version_id>/submit-for-approval/',VersionLifecycle.as_view(action='submit')),path('api/versions/<uuid:version_id>/approve/',VersionLifecycle.as_view(action='approve')),path('api/versions/<uuid:version_id>/reject/',VersionLifecycle.as_view(action='reject')),path('api/versions/<uuid:version_id>/publish/',VersionLifecycle.as_view(action='publish')),path('api/versions/<uuid:version_id>/audit/',VersionAudit.as_view())]
urlpatterns += [path('api/timetable-approvals/', ApprovalQueue.as_view())]
urlpatterns += [path('api/versions/<uuid:version_id>/review/', VersionReview.as_view()),path('api/versions/<uuid:version_id>/history/', VersionAudit.as_view())]
urlpatterns += [path('api/versions/<uuid:version_id>/create-draft/', CreateDraft.as_view()),path('api/versions/compare/', VersionCompare.as_view())]
urlpatterns += [path('api/notifications/', NotificationList.as_view()),path('api/notifications/unread-count/', NotificationUnreadCount.as_view()),path('api/notifications/<uuid:notification_id>/read/', NotificationRead.as_view()),path('api/notifications/mark-all-read/', NotificationMarkAllRead.as_view()),path('api/notifications/preferences/',NotificationPreferences.as_view()),path('api/notifications/whatsapp/webhook/',WhatsAppWebhook.as_view())]
urlpatterns += [path('api/reports/faculty-workload/options/',FacultyWorkloadOptionsView.as_view()),path('api/reports/faculty-workload/',FacultyWorkloadView.as_view()),path('api/reports/room-utilization/',RoomUtilizationView.as_view()),path('api/reports/section-timetable/options/',SectionTimetableOptionsView.as_view()),path('api/reports/section-timetable/visual/',SectionTimetableVisualView.as_view()),path('api/reports/section-timetable/',SectionTimetableReportView.as_view()),path('api/reports/faculty-timetable/options/',FacultyTimetableOptionsView.as_view()),path('api/reports/faculty-timetable/visual/',FacultyTimetableVisualView.as_view()),path('api/reports/faculty-timetable/',FacultyTimetableReportView.as_view()),path('api/reports/room-timetable/options/',RoomTimetableOptionsView.as_view()),path('api/reports/room-timetable/visual/',RoomTimetableVisualView.as_view()),path('api/reports/room-timetable/',RoomTimetableView.as_view()),path('api/reports/course-allocation/options/',CourseAllocationOptionsView.as_view()),path('api/reports/course-allocation/visual/',CourseAllocationVisualView.as_view()),path('api/reports/course-allocation/',CourseAllocationView.as_view()),path('api/reports/unscheduled/',UnscheduledView.as_view()),path('api/reports/conflicts/',ConflictsView.as_view()),path('api/reports/free-rooms/',FreeRoomsView.as_view()),path('api/reports/faculty-arrangements/',FacultyArrangementsView.as_view()),path('api/reports/version-activity/',VersionActivityView.as_view()),path('api/reports/analytics/',AnalyticsView.as_view())]
urlpatterns += [path('api/health/',HealthView.as_view())]
urlpatterns += [path('api/faculty-workload-policy/',FacultyWorkloadPolicyView.as_view()),path('api/faculty-workload-policy/overrides/',FacultyWorkloadOverrideView.as_view())]
urlpatterns += [path('api/faculty-workload-overrides/',FacultyWorkloadOverrideList.as_view()),path('api/faculty-workload-overrides/<uuid:request_id>/',FacultyWorkloadOverrideDetail.as_view()),path('api/faculty-workload-overrides/<uuid:request_id>/<str:action>/',FacultyWorkloadOverrideDetail.as_view()),path('api/faculty-workload-overrides/<uuid:request_id>/history/',FacultyWorkloadOverrideDetail.as_view())]
urlpatterns += [path('api/temporary-schedules/',TemporaryPlanList.as_view()),path('api/temporary-schedules/options/',TemporaryPlanOptions.as_view()),path('api/temporary-schedules/section-options/',TemporarySectionOptions.as_view()),path('api/temporary-schedules/slot-options/',TemporarySlotOptions.as_view()),path('api/temporary-schedules/room-options/',TemporaryRoomOptions.as_view()),path('api/temporary-schedules/faculty-options/',TemporaryFacultyOptions.as_view()),path('api/temporary-schedules/<uuid:plan_id>/',TemporaryPlanDetail.as_view()),path('api/temporary-schedules/<uuid:plan_id>/blocks/',TemporaryPlanBlocks.as_view()),path('api/temporary-schedules/<uuid:plan_id>/blocks/<int:block_id>/',TemporaryPlanBlockDetail.as_view()),path('api/temporary-schedules/<uuid:plan_id>/<str:action>/',TemporaryPlanReview.as_view())]
from common.reset_views import data_reset_preview, data_reset_execute
from common.timeslot_views import timeslot_import, timeslot_import_template
urlpatterns += [path('api/imports/time-slots/template/', timeslot_import_template), path('api/imports/time-slots/<str:action>/', timeslot_import)]
urlpatterns += [path('api/admin/data-reset/preview/', data_reset_preview), path('api/admin/data-reset/execute/', data_reset_execute)]
urlpatterns += [path('api/course-offering-reconciliation/report/', CourseOfferingReconciliationReport.as_view()),path('api/course-offering-reconciliation/plans/', CourseOfferingReconciliationPlans.as_view()),path('api/course-offering-reconciliation/plans/<uuid:plan_id>/<str:action>/', CourseOfferingReconciliationPlanAction.as_view()),path('api/course-offering-reconciliation/plans/<uuid:plan_id>/items/<uuid:item_id>/<str:action>/', CourseOfferingReconciliationPlanAction.as_view())]
urlpatterns += [path('api/academic-reconciliation/requirements/', VersionedRequirementPlans.as_view()),path('api/academic-reconciliation/requirements/<uuid:plan_id>/<str:action>/', VersionedRequirementPlanAction.as_view()),path('api/academic-reconciliation/requirements/<uuid:plan_id>/items/<uuid:item_id>/<str:action>/', VersionedRequirementPlanAction.as_view()),path('api/versions/<uuid:version_id>/effective-requirements/', EffectiveRequirementView.as_view()),path('api/academic-reconciliation/requirements/items/<uuid:item_id>/history/', AcademicRequirementHistory.as_view())]
urlpatterns += [path('api/academic-reconciliation/mappings/', VersionSectionMappingReviews.as_view()),path('api/academic-reconciliation/mappings/<uuid:review_id>/history/', AcademicMappingHistory.as_view()),path('api/academic-reconciliation/mappings/<uuid:review_id>/<str:action>/', VersionSectionMappingAction.as_view())]
from academics.decision_center_views import AcademicDecisionCenter
urlpatterns += [path('api/versions/<uuid:version_id>/academic-decision-center/<str:tab>/', AcademicDecisionCenter.as_view())]
urlpatterns += [path('api/faculty-arrangements/',ArrangementView.as_view()),path('api/faculty-arrangements/my-classes/',MyArrangementClassesView.as_view()),path('api/faculty-arrangements/bulk/',ArrangementBulkView.as_view()),path('api/faculty-arrangements/received-attendance/',ReceivedArrangementAttendanceView.as_view()),path('api/faculty-arrangements/<uuid:arrangement_id>/reassign/',ArrangementReassignView.as_view()),path('api/faculty-arrangements/<uuid:arrangement_id>/cancel/',ArrangementCancelView.as_view()),path('api/faculty-arrangements/available-faculty/',AvailableFacultyView.as_view()),path('api/faculty-arrangements/availability-matrix/',AvailabilityMatrixView.as_view()),path('api/faculty-arrangements/affected-classes/',AffectedClassesView.as_view()),path('api/faculty-arrangements/summary/',ArrangementSummaryView.as_view()),path('api/faculty-arrangements/<uuid:arrangement_id>/attendance/',ArrangementEvidenceView.as_view()),path('api/faculty-arrangements/<uuid:arrangement_id>/attendance/<uuid:evidence_id>/view/',ArrangementEvidenceView.as_view())]

urlpatterns += [path('api/training-schedules/',TrainingSchedules.as_view()),path('api/training-schedules/<uuid:plan_id>/pdf/',TrainingSchedulePdf.as_view()),path('api/training-schedules/<uuid:plan_id>/timetables-pdf/',TrainingSectionTimetablesPdf.as_view())]

from scheduling.sheet_views import ApplyOfferingFaculty, PublishSheetDraft, SyncSheet, TestSheetEmail
urlpatterns += [path('api/timetable/sync-sheet/',SyncSheet.as_view()),path('api/timetable/sync-sheet/<uuid:version_id>/publish/',PublishSheetDraft.as_view()),path('api/timetable/sync-sheet/<uuid:version_id>/test-email/',TestSheetEmail.as_view()),path('api/timetable/sync-sheet/<uuid:version_id>/apply-offering-faculty/',ApplyOfferingFaculty.as_view())]
urlpatterns += [path('', include('broadcasts.urls'))]

from scheduling import timetable_mail_views as _tmv
urlpatterns += [
    path('api/timetable-mail/options/', _tmv.TimetableMailOptions.as_view()),
    path('api/timetable-mail/preview/', _tmv.TimetableMailPreview.as_view()),
    path('api/timetable-mail/send/', _tmv.TimetableMailSend.as_view()),
    path('api/timetable-mail/test/', _tmv.TimetableMailTest.as_view()),
    path('api/timetable-mail/status/', _tmv.TimetableMailStatus.as_view()),
    path('api/timetable-mail/retry-failed/', _tmv.TimetableMailRetryFailed.as_view()),
]

from scheduling.faculty_page_views import FacultyTemporaryChanges, FacultyTimetablePage, FacultyTimetablePdf
urlpatterns += [
    path('api/faculty-timetable-page/me/', FacultyTimetablePage.as_view()),
    path('api/faculty-timetable-page/me/pdf/', FacultyTimetablePdf.as_view()),
    path('api/faculty-timetable-page/me/temporary/', FacultyTemporaryChanges.as_view()),
    path('api/faculty-timetable-page/<uuid:faculty_id>/', FacultyTimetablePage.as_view()),
    path('api/faculty-timetable-page/<uuid:faculty_id>/pdf/', FacultyTimetablePdf.as_view()),
]

from push.views import ChangeNoticeSummary, ChangePreview, MyDevices, NotificationSettingsView, PushTest, PushTestFaculty, TestReminder, UnregisterDevice  # noqa: E402
urlpatterns += [
    path('api/me/devices/', MyDevices.as_view()),
    path('api/me/devices/unregister/', UnregisterDevice.as_view()),
    path('api/me/notification-settings/', NotificationSettingsView.as_view()),
    path('api/me/notification-settings/test/', TestReminder.as_view()),
]

# Mobile app Browse (read only): HOD, Dean, Timetable Coordinator and Super Admin.
from scheduling.browse_views import BrowseOptions, BrowseTimetable, BrowseWorkload  # noqa: E402
urlpatterns += [
    path('api/browse/options/', BrowseOptions.as_view()),
    path('api/browse/timetable/', BrowseTimetable.as_view()),
    path('api/browse/workload/', BrowseWorkload.as_view()),
]

urlpatterns += [
    path('api/versions/<uuid:version_id>/change-preview/', ChangePreview.as_view()),
    path('api/versions/<uuid:version_id>/change-notices/', ChangeNoticeSummary.as_view()),
    path('api/push/test/', PushTest.as_view()),
    path('api/push/test/faculty/', PushTestFaculty.as_view()),
]
