from django.utils import timezone
from .models import GovAlert


CHANNEL_MAP = {
    'police': '112_ERSS',
    'fire_rescue': 'fire_101',
    'ambulance_medical': 'ambulance_108',
    'women_support': 'women_181',
    'child_protection': 'child_1098',
    'traffic_police': 'traffic_1073',
    'disaster_management': 'disaster_1077',
    'railway_police': 'railway_139',
}


class GovAlertService:
    @staticmethod
    def trigger_emergency_alert(emergency, channel='112_ERSS', triage=None):
        """
        Dispatches official department alerts in parallel with community networks.
        Stores verified District HelplineRegistry contacts and multi-department routing.
        """
        from incident.models import IncidentEvent

        triage = triage or {}
        lead_dept = triage.get('lead_department', 'police')
        rec_depts = triage.get('recommended_departments') or [lead_dept]
        helplines = triage.get('verified_helplines') or []
        dispatch_status = triage.get('police_dispatch_status', 'DISPATCHED')
        if dispatch_status not in ('DISPATCHED', 'STANDBY'):
            dispatch_status = 'DISPATCHED'

        # Primary official alert (always logs 112_ERSS / lead channel)
        primary_channel = channel or CHANNEL_MAP.get(lead_dept, '112_ERSS')
        alert = GovAlert.objects.create(
            sos_event=emergency,
            channel=primary_channel,
            lead_department=lead_dept,
            recommended_helplines=helplines,
            delivery_status=dispatch_status,
            response_payload={
                'lat': emergency.latitude,
                'lng': emergency.longitude,
                'victim': emergency.victim.username,
                'phone': emergency.victim.phone,
                'emergency_type': triage.get('emergency_type', 'uncertain_general'),
                'severity': triage.get('severity', 'CRITICAL'),
                'confidence_pct': triage.get('confidence_pct', 0),
                'human_review_required': triage.get('human_review_required', False),
                'recommended_departments': rec_depts,
                'hazards': triage.get('hazards', []),
                'caller_original_text': triage.get('caller_original_text', ''),
                'dispatched_at': timezone.now().isoformat(),
            },
        )

        # Log supporting multi-department alerts if triage flagged additional services
        for dept_key in rec_depts:
            sub_channel = CHANNEL_MAP.get(dept_key)
            if sub_channel and sub_channel != primary_channel:
                GovAlert.objects.create(
                    sos_event=emergency,
                    channel=sub_channel,
                    lead_department=dept_key,
                    recommended_helplines=[h for h in helplines if h.get('department_key') == dept_key] or helplines[:1],
                    delivery_status='DISPATCHED' if emergency.severity != 'MEDIUM' else dispatch_status,
                    response_payload={
                        'lat': emergency.latitude,
                        'lng': emergency.longitude,
                        'role': 'supporting_department',
                        'lead_department': lead_dept,
                        'dispatched_at': timezone.now().isoformat(),
                    },
                )

        dept_list_txt = ', '.join(d.replace('_', ' ').title() for d in rec_depts)
        nums_txt = ', '.join(h.get('public_helpline', '') for h in helplines if h.get('public_helpline')) or '112'
        IncidentEvent.objects.create(
            emergency=emergency,
            event_name='GOV_ALERT_DISPATCHED',
            description=(
                f"Multi-department alert ({dispatch_status}) via {primary_channel}. "
                f"Departments: {dept_list_txt}. Verified Helplines: {nums_txt}."
            ),
            latitude=emergency.latitude,
            longitude=emergency.longitude,
        )

        return alert
