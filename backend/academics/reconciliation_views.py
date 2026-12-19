from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .course_offering_reconciliation import (
    apply_plan, create_plan, decide_item, offering_reconciliation_report,
    preview_plan, rollback_plan,
)
from .models import CourseOfferingReconciliationItem, CourseOfferingReconciliationPlan


def _error(exc):
    if isinstance(exc, PermissionError):
        return Response({'detail': str(exc)}, status=403)
    if isinstance(exc, ValidationError):
        return Response({'detail': exc.message_dict if hasattr(exc, 'message_dict') else exc.messages}, status=400)
    raise exc


def _serialize_plan(plan):
    return {
        'id': str(plan.pk), 'title': plan.title, 'status': plan.status,
        'created_by': str(plan.created_by_id), 'created_at': plan.created_at,
        'applied_by': str(plan.applied_by_id) if plan.applied_by_id else None,
        'applied_at': plan.applied_at, 'rolled_back_by': str(plan.rolled_back_by_id) if plan.rolled_back_by_id else None,
        'rolled_back_at': plan.rolled_back_at, 'post_apply_preflight': plan.post_apply_preflight,
        'items': [{
            'id': str(item.pk), 'offering_id': str(item.offering_id), 'action': item.action,
            'rationale': item.rationale, 'evidence': item.evidence, 'decision': item.decision,
            'decision_by': str(item.decision_by_id) if item.decision_by_id else None,
            'decision_note': item.decision_note, 'decided_at': item.decided_at,
        } for item in plan.items.all()],
    }


class CourseOfferingReconciliationReport(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        sections = request.query_params.getlist('section_id') or None
        return Response({'read_only': True, 'offerings': offering_reconciliation_report(sections)})


class CourseOfferingReconciliationPlans(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        plans = CourseOfferingReconciliationPlan.objects.prefetch_related('items').select_related('created_by')
        return Response([_serialize_plan(plan) for plan in plans])

    def post(self, request):
        try:
            plan = create_plan(title=request.data.get('title', ''), items=request.data.get('items', []), actor=request.user)
        except (PermissionError, ValidationError) as exc:
            return _error(exc)
        return Response(_serialize_plan(plan), status=201)


class CourseOfferingReconciliationPlanAction(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, plan_id, action, item_id=None):
        plan = get_object_or_404(CourseOfferingReconciliationPlan, pk=plan_id)
        try:
            if action in ('approve', 'reject'):
                item = get_object_or_404(CourseOfferingReconciliationItem, pk=item_id, plan=plan)
                decision = CourseOfferingReconciliationItem.Decision.APPROVED if action == 'approve' else CourseOfferingReconciliationItem.Decision.REJECTED
                decide_item(item=item, actor=request.user, decision=decision, note=request.data.get('note'))
                return Response(_serialize_plan(plan))
            if action == 'preview':
                return Response(preview_plan(plan))
            if action == 'apply':
                return Response(_serialize_plan(apply_plan(plan_id=plan.pk, actor=request.user)))
            if action == 'rollback':
                return Response(_serialize_plan(rollback_plan(plan_id=plan.pk, actor=request.user)))
            return Response({'detail': 'Unknown reconciliation action.'}, status=404)
        except (PermissionError, ValidationError) as exc:
            return _error(exc)
