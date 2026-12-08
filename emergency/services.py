import logging
import sys
import threading
from django.conf import settings
from django.utils import timezone
from django.db import transaction
from .models import Emergency
from .triage import JevSystemOneTriage
from .system2 import SystemTwoCoPilot
from notifications.services import NotificationService

logger = logging.getLogger(__name__)


class EmergencyService:

    @staticmethod
    def create_emergency(user, latitude, longitude, trigger_type='button', description=''):
        """
        Create emergency, run System 1 (Jev) fast classification (<500ms, never blocks SOS),
        and dispatch Official Departments, Organizations, Trusted Circle, and Informed Local Residents in parallel.
        System 2 (Gemini 4 Hydrogen) generates briefings non-blockingly after dispatch.
        """
        from organization.models import Organization
        nearby_org_types = list(
            Organization.objects.filter(is_verified=True).values_list('org_type', flat=True).distinct()
        )

        triage = JevSystemOneTriage.classify(
            description=description,
            trigger_type=trigger_type,
            latitude=latitude,
            longitude=longitude,
            nearby_org_types=nearby_org_types,
            location_source='browser_gps' if latitude and longitude else 'fallback',
        )

        emergency = Emergency.objects.create(
            victim=user,
            latitude=latitude,
            longitude=longitude,
            trigger_type=trigger_type,
            description=description or triage['neutral_summary'],
            caller_original_text=triage['caller_original_text'],
            emergency_type=triage['emergency_type'],
            severity=triage['severity'],
            lead_department=triage['lead_department'],
            triage_confidence=triage['confidence'],
            human_review_required=triage['human_review_required'],
            triage_engine=triage['engine'],
            triage_latency_ms=triage['latency_ms'],
            triage_payload=triage,
            status='ACTIVE',
        )

        # 1. Create initial incident event + System 1 triage log
        EmergencyService._create_event(emergency, 'SOS_CREATED', latitude, longitude)
        EmergencyService._create_event(
            emergency,
            'TRIAGE_CLASSIFIED',
            latitude,
            longitude,
            description=triage['neutral_summary'],
        )

        # 2. Notify trusted contacts (excludes spouse contact when domestic conflict flagged)
        EmergencyService._notify_trusted_contacts(emergency, triage=triage)

        # 3. Channel 1: Alert nearby Local Residents with Informed Hazard Banner + Safe Goal
        EmergencyService._alert_nearby_residents(emergency, triage=triage)

        # 4. Channel 2: Alert nearby Organizations prioritized by matching org_type
        EmergencyService._alert_nearby_organizations(emergency, triage=triage)

        # 5. Channel 3: Alert Official Departments + Verified District Helplines in parallel
        EmergencyService._alert_government_emergency(emergency, triage=triage)

        # 6. Schedule non-blocking System 2 Briefing (immediate deterministic offline, async Gemini 4 when key present)
        is_testing = 'test' in sys.argv
        has_gemini = bool(getattr(settings, 'GEMINI_API_KEY', ''))
        if has_gemini and not is_testing:
            def _bg_brief(em_id):
                try:
                    em_obj = Emergency.objects.get(pk=em_id)
                    SystemTwoCoPilot.generate_police_handoff_brief(em_obj, save_to_emergency=True)
                except Exception as exc:
                    logger.warning(f"[System2] Background brief failed: {exc}")
            threading.Thread(target=_bg_brief, args=(emergency.id,), daemon=True).start()
        else:
            SystemTwoCoPilot.generate_police_handoff_brief(emergency, save_to_emergency=True)

        return emergency

    @staticmethod
    def _notify_trusted_contacts(emergency, triage=None):
        from community.models import TrustedContact
        from notifications.services import trigger_twilio_call_or_sms

        triage = triage or getattr(emergency, 'triage_payload', None) or {}
        exclude_spouse = bool(triage.get('exclude_spouse_contact'))

        contacts = TrustedContact.objects.filter(user=emergency.victim, is_active=True).select_related('contact')
        caution = triage.get('trusted_circle_note', '')

        for tc in contacts:
            if exclude_spouse and tc.relation == 'spouse':
                logger.info(
                    f"[EmergencyService] Skipping spouse contact #{tc.id} on domestic SOS #{emergency.id} for victim safety."
                )
                continue

            if tc.contact:
                emergency.notified_contacts.add(tc.contact)
                NotificationService.send_sos_alert_to_contact(tc.contact, emergency, triage=triage)

            phone = tc.display_phone
            if phone and tc.alert_sms:
                victim_name = emergency.victim.full_name or emergency.victim.username
                cat_label = triage.get('category_label', 'Emergency SOS')
                sms_body = (
                    f"🆘 SOS ALERT [{cat_label}]! {victim_name} triggered safety alarm. "
                    f"{caution} Location: ({emergency.latitude:.4f}, {emergency.longitude:.4f}). "
                    f"Live Tracker: /emergency/{emergency.id}/track/"
                )
                trigger_twilio_call_or_sms(phone, sms_body)

            desc = f"Alert dispatched to trusted contact {tc.name or tc.display_name}" + (f" ({phone})" if phone else "")
            EmergencyService._create_event(
                emergency,
                'CONTACT_NOTIFIED',
                emergency.latitude,
                emergency.longitude,
                description=desc,
                actor=tc.contact,
            )

    @staticmethod
    def _alert_nearby_residents(emergency, triage=None):
        from local_residents.models import LocalResidentResponse

        triage = triage or getattr(emergency, 'triage_payload', None) or {}
        nearby_residents = emergency.get_nearby_residents(radius_km=3)
        priority_skill = (triage.get('priority_resident_skill') or '').lower()

        # Sort so residents holding the matching priority skill (e.g. First Aid for medical) come first
        if priority_skill:
            nearby_residents.sort(
                key=lambda r: (
                    0 if priority_skill in (r.skills or '').lower() else 1,
                    getattr(r, 'distance_km', 99),
                    -getattr(r, 'trust_score', 0),
                )
            )

        risk_tier = triage.get('resident_risk_tier', 'CAUTION_UNKNOWN')
        safe_goal = triage.get('resident_safe_goal', '')

        for resident in nearby_residents:
            resp, created = LocalResidentResponse.objects.get_or_create(
                sos_event=emergency,
                resident=resident,
                defaults={
                    'status': 'notified',
                    'disclosed_hazard_tier': risk_tier,
                    'safe_goal_text': safe_goal,
                },
            )
            if not created:
                resp.disclosed_hazard_tier = risk_tier
                resp.safe_goal_text = safe_goal
                resp.save(update_fields=['disclosed_hazard_tier', 'safe_goal_text'])

            NotificationService.send_sos_alert_to_resident(resident.user, emergency, resident=resident, triage=triage)

            if resident.user:
                try:
                    emergency.notified_contacts.add(resident.user)
                except Exception:
                    pass

            name = resident.user.get_full_name() or resident.user.username
            dist_txt = (
                f"{resident.distance_km*1000:.0f}m away"
                if resident.distance_km < 1
                else f"{resident.distance_km:.1f}km away"
            )
            desc = (
                f"Informed alert [{risk_tier}] dispatched to local citizen {name} "
                f"({resident.badge_title}) - ~{dist_txt}"
            )
            EmergencyService._create_event(
                emergency,
                'RESIDENT_NOTIFIED',
                emergency.latitude,
                emergency.longitude,
                description=desc,
                actor=resident.user,
            )

    @staticmethod
    def _alert_nearby_organizations(emergency, triage=None):
        from organization.models import OrgResponse, Organization

        triage = triage or getattr(emergency, 'triage_payload', None) or {}
        priority_org_types = triage.get('priority_org_types') or ['hospital', 'college', 'company', 'ngo', 'government']
        nearby_volunteers = emergency.get_nearby_org_volunteers(radius_km=3)

        notified_orgs = set()
        for vol in nearby_volunteers:
            OrgResponse.objects.get_or_create(
                sos_event=emergency,
                organization=vol.organization,
                defaults={
                    'volunteer': vol,
                    'dashboard_alert_sent_at': timezone.now(),
                    'status': 'notified',
                },
            )
            notified_orgs.add(vol.organization.id)
            NotificationService.send_sos_alert_to_org_volunteer(vol.user, vol.organization, emergency, triage=triage)
            EmergencyService._create_event(
                emergency,
                'ORG_VOLUNTEER_NOTIFIED',
                emergency.latitude,
                emergency.longitude,
                description=f"Priority {vol.organization.get_org_type_display()} safe-haven alert sent to {vol.organization.name}",
            )

        # Rank remaining verified organizations so matching org_type (e.g. hospital for medical) alerts first
        remaining_orgs = list(Organization.objects.filter(is_verified=True).exclude(id__in=notified_orgs))
        remaining_orgs.sort(
            key=lambda org: priority_org_types.index(org.org_type) if org.org_type in priority_org_types else 99
        )
        for org in remaining_orgs[:6]:
            OrgResponse.objects.get_or_create(
                sos_event=emergency,
                organization=org,
                defaults={
                    'dashboard_alert_sent_at': timezone.now(),
                    'status': 'notified',
                },
            )

    @staticmethod
    def _alert_government_emergency(emergency, triage=None):
        try:
            from gov_alerts.services import GovAlertService
            GovAlertService.trigger_emergency_alert(emergency, channel='112_ERSS', triage=triage)
        except Exception as e:
            logger.error(f"Gov alert error: {e}")

    @staticmethod
    def record_resident_choice(emergency, responder_user, choice, reason=''):
        """
        Records a Local Resident's Informed Choice after seeing the hazard disclosure:
        - Safe non-confrontational acceptance ('witness_safe', 'safe_haven_door', 'first_aid', 'safe_escort')
        - Explicit decline ('decline_unsafe')
        """
        from local_residents.models import LocalResident, LocalResidentResponse

        resident = LocalResident.objects.filter(user=responder_user).first()
        if not resident:
            return None

        resp, _ = LocalResidentResponse.objects.get_or_create(
            sos_event=emergency,
            resident=resident,
            defaults={
                'disclosed_hazard_tier': (emergency.triage_payload or {}).get('resident_risk_tier', 'CAUTION_UNKNOWN'),
                'safe_goal_text': (emergency.triage_payload or {}).get('resident_safe_goal', ''),
            },
        )
        resp.responder_choice = choice
        resp.declined_reason = (reason or '')[:200]
        resp.responded_at = timezone.now()

        if choice == 'decline_unsafe':
            resp.status = 'declined'
            resp.save()
            EmergencyService._create_event(
                emergency,
                'RESIDENT_DECLINED',
                emergency.latitude,
                emergency.longitude,
                description=f"Local resident declined alert ({reason or 'Scene unsafe / unavailable'})",
                actor=responder_user,
            )
            return resp

        resp.status = 'acknowledged'
        resp.acknowledged_at = timezone.now()
        resp.save()

        # Assign first responder if still ACTIVE
        if emergency.status == 'ACTIVE':
            EmergencyService.accept_emergency(emergency, responder_user)
        else:
            EmergencyService._create_event(
                emergency,
                'RESIDENT_ACCEPTED',
                emergency.latitude,
                emergency.longitude,
                description=f"Local resident selected safe support role: {resp.get_responder_choice_display()}",
                actor=responder_user,
            )
        return resp

    @staticmethod
    def accept_emergency(emergency, responder_user):
        """
        Accepts emergency with select_for_update race-condition protection (Doc 18).
        Updates per-responder acknowledgment state in LocalResidentResponse / OrgResponse.
        """
        with transaction.atomic():
            locked_emergency = Emergency.objects.select_for_update().get(pk=emergency.pk)
            locked_emergency.status = 'ACCEPTED'
            locked_emergency.assigned_responder = responder_user
            locked_emergency.save()

            from local_residents.models import LocalResident, LocalResidentResponse
            resident = LocalResident.objects.filter(user=responder_user).first()
            if resident:
                resp, _ = LocalResidentResponse.objects.get_or_create(sos_event=locked_emergency, resident=resident)
                resp.status = 'acknowledged'
                resp.acknowledged_at = timezone.now()
                resp.responded_at = timezone.now()
                if not resp.responder_choice:
                    resp.responder_choice = 'witness_safe'
                resp.save()
                EmergencyService._create_event(
                    locked_emergency,
                    'RESIDENT_ACCEPTED',
                    locked_emergency.latitude,
                    locked_emergency.longitude,
                    description=f"Verified resident accepted safe support role ({resp.get_responder_choice_display()})",
                    actor=responder_user,
                )

            from organization.models import OrgVolunteer, OrgResponse
            volunteer = OrgVolunteer.objects.filter(user=responder_user).first()
            if volunteer:
                org_resp, _ = OrgResponse.objects.get_or_create(sos_event=locked_emergency, organization=volunteer.organization)
                org_resp.volunteer = volunteer
                org_resp.status = 'acknowledged'
                org_resp.acknowledged_at = timezone.now()
                org_resp.save()
                EmergencyService._create_event(
                    locked_emergency,
                    'ORG_VOLUNTEER_ACCEPTED',
                    locked_emergency.latitude,
                    locked_emergency.longitude,
                    actor=responder_user,
                )

            try:
                from incident_records.services import IncidentRecordService
                network_source = 'organization' if volunteer else 'local_resident'
                IncidentRecordService.create_dispatch_record(
                    emergency=locked_emergency,
                    responder_user=responder_user,
                    network_source=network_source,
                )
            except Exception as e:
                logger.error(f"[EmergencyService] IncidentRecord creation error: {e}")

        return locked_emergency

    @staticmethod
    def close_emergency(emergency):
        emergency.status = 'CLOSED'
        emergency.closed_at = timezone.now()
        emergency.save()
        EmergencyService._create_event(emergency, 'EMERGENCY_CLOSED', emergency.latitude, emergency.longitude)
        return emergency

    @staticmethod
    def _create_event(emergency, event_name, latitude, longitude, description='', actor=None):
        from incident.models import IncidentEvent
        IncidentEvent.objects.create(
            emergency=emergency,
            event_name=event_name,
            latitude=latitude,
            longitude=longitude,
            description=description,
            actor=actor,
        )
