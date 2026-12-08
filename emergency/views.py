from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.http import JsonResponse
from django.core.paginator import Paginator
from .models import Emergency
from .services import EmergencyService
import math
import random


@login_required
def sos_view(request):
    """Main SOS trigger page."""
    active = Emergency.objects.filter(victim=request.user, status='ACTIVE').first()
    context = {
        'active_emergency': active,
    }
    return render(request, 'emergency/sos.html', context)


def trigger_sos(request):
    """Handle SOS button press with duplicate prevention, robust fallback, and honest messaging."""
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json'

    if not request.user.is_authenticated:
        if is_ajax:
            from .triage import JevSystemOneTriage
            guest_desc = ''
            guest_lat, guest_lng = 28.4703, 77.4939
            if request.content_type == 'application/json':
                try:
                    import json
                    bd = json.loads(request.body.decode('utf-8') or '{}')
                    guest_desc = bd.get('description', '')
                    guest_lat = float(bd.get('latitude') or guest_lat)
                    guest_lng = float(bd.get('longitude') or guest_lng)
                except Exception:
                    pass
            guest_triage = JevSystemOneTriage.classify(
                description=guest_desc,
                trigger_type='voice' if guest_desc else 'button',
                latitude=guest_lat,
                longitude=guest_lng,
            )
            return JsonResponse({
                'success': True,
                'status': 'ok',
                'emergency_id': 'GUEST-LIVE',
                'guest': True,
                'triage': guest_triage,
                'message': 'Guest distress beacon analyzed by System 1 triage. For direct police intervention, call 112 directly!'
            })
        from django.conf import settings
        from django.contrib.auth.views import redirect_to_login
        return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)

    if request.method == 'POST':
        lat = None
        lng = None
        trigger_type = 'button'
        description = ''

        if request.content_type == 'application/json':
            try:
                import json
                body_data = json.loads(request.body.decode('utf-8') or '{}')
                lat = body_data.get('latitude')
                lng = body_data.get('longitude')
                trigger_type = body_data.get('trigger_type', 'button')
                description = body_data.get('description', '')
            except Exception:
                pass

        if not lat or not lng:
            lat = request.POST.get('latitude')
            lng = request.POST.get('longitude')
            trigger_type = request.POST.get('trigger_type', trigger_type)
            description = request.POST.get('description', description)

        if not lat or not lng:
            # Fallback to default user location or Delhi coordinates (never fail an SOS due to GPS)
            lat = getattr(request.user, 'latitude', None) or 28.6139
            lng = getattr(request.user, 'longitude', None) or 77.2090

        # SOS Duplicate Prevention: Check if user already has an active emergency
        active_existing = Emergency.objects.filter(victim=request.user, status='ACTIVE').first()
        if active_existing:
            try:
                active_existing.latitude = float(lat)
                active_existing.longitude = float(lng)
                active_existing.save(update_fields=['latitude', 'longitude'])
            except Exception:
                pass

            if is_ajax:
                return JsonResponse({
                    'success': True,
                    'status': 'ok',
                    'emergency_id': active_existing.id,
                    'emergency_status': active_existing.status,
                    'triage': active_existing.triage_payload or {},
                    'track_url': f'/emergency/{active_existing.id}/track/',
                    'message': f'Active SOS #{active_existing.id} updated with your live position. Responders & contacts notified.'
                })
            messages.info(request, f'Reconnected to your active emergency #{active_existing.id}.')
            return redirect('emergency_track', pk=active_existing.id)

        try:
            emergency = EmergencyService.create_emergency(
                user=request.user,
                latitude=float(lat),
                longitude=float(lng),
                trigger_type=trigger_type,
                description=description
            )
        except Exception as e:
            if is_ajax:
                return JsonResponse({'success': False, 'status': 'error', 'error': str(e)}, status=500)
            messages.error(request, f'Error triggering emergency: {e}')
            return redirect('sos')

        msg = f'SOS Alert broadcast! Emergency #{emergency.id} is active. Responders and contacts alerted. Call 112 for direct police dispatch.'
        if is_ajax:
            return JsonResponse({
                'success': True,
                'status': 'ok',
                'emergency_id': emergency.id,
                'emergency_status': emergency.status,
                'triage': emergency.triage_payload or {},
                'track_url': f'/emergency/{emergency.id}/track/',
                'message': msg
            })

        messages.success(request, msg)
        return redirect('emergency_track', pk=emergency.id)

    return redirect('sos')


@login_required
def emergency_track(request, pk):
    """Live tracking page for an emergency."""
    emergency = get_object_or_404(Emergency, pk=pk)
    if emergency.victim != request.user and request.user not in emergency.notified_contacts.all():
        if not (request.user.is_staff or request.user.is_local_resident() or request.user.role == 'organization'):
            messages.error(request, 'Access denied.')
            return redirect('dashboard')

    from incident.models import IncidentEvent
    from incident_records.services import IncidentRecordService
    from local_residents.models import LocalResidentResponse
    from gov_alerts.registry import lookup_verified_helplines
    from .system2 import SystemTwoCoPilot

    events = IncidentEvent.objects.filter(emergency=emergency).order_by('timestamp')
    masked_responder_info = IncidentRecordService.get_masked_responder_info(emergency, request.user)
    dispatch_record = emergency.dispatch_records.order_by('-acknowledged_at').first()

    triage = emergency.triage_payload or {}
    verified_helplines = triage.get('verified_helplines') or lookup_verified_helplines(
        emergency.latitude,
        emergency.longitude,
        triage.get('recommended_departments', ['police']),
    )

    resident_response = None
    if hasattr(request.user, 'local_resident_profile'):
        resident_response = LocalResidentResponse.objects.filter(
            sos_event=emergency,
            resident=request.user.local_resident_profile,
        ).first()

    system2_brief = emergency.system2_brief or SystemTwoCoPilot.generate_police_handoff_brief(
        emergency, save_to_emergency=True
    )
    dispatcher_guidance = ''
    if emergency.human_review_required and (request.user.is_staff or request.user.role in ('police', 'admin')):
        dispatcher_guidance = SystemTwoCoPilot.analyze_uncertain_alert(emergency)

    import os
    twilio_configured = bool(os.getenv('TWILIO_ACCOUNT_SID') and os.getenv('TWILIO_AUTH_TOKEN') and os.getenv('TWILIO_PHONE_NUMBER'))

    context = {
        'emergency': emergency,
        'events': events,
        'masked_responder': masked_responder_info,
        'dispatch_record': dispatch_record,
        'is_victim': emergency.victim == request.user,
        'is_responder': emergency.assigned_responder == request.user,
        'can_choose_resident_role': request.user != emergency.victim and getattr(request.user, 'can_act_as_helper', False),
        'resident_response': resident_response,
        'triage': triage,
        'verified_helplines': verified_helplines,
        'system2_brief': system2_brief,
        'dispatcher_guidance': dispatcher_guidance,
        'twilio_configured': twilio_configured,
    }
    return render(request, 'emergency/track.html', context)


@login_required
@require_POST
def resident_respond_choice(request, pk):
    """
    Records a Local Resident's Informed Choice after hazard disclosure:
    safe support role ('witness_safe', 'safe_haven_door', 'first_aid', 'safe_escort')
    or explicit decline ('decline_unsafe').
    """
    if not getattr(request.user, 'can_act_as_helper', False):
        messages.error(request, 'Only verified community helpers can respond to SOS dispatches.')
        return redirect('verification_status')

    emergency = get_object_or_404(Emergency, pk=pk)
    choice = request.POST.get('choice', 'witness_safe').strip()
    reason = request.POST.get('declined_reason', '').strip()
    valid_choices = {'witness_safe', 'safe_haven_door', 'first_aid', 'safe_escort', 'decline_unsafe'}
    if choice not in valid_choices:
        choice = 'witness_safe'

    resp = EmergencyService.record_resident_choice(emergency, request.user, choice=choice, reason=reason)
    if choice == 'decline_unsafe':
        messages.info(request, f'You safely declined Emergency #{emergency.id}. Thank you for prioritizing scene safety.')
    elif resp:
        messages.success(request, f'Safe role recorded: {resp.get_responder_choice_display()}. Follow the safety rules below.')
    return redirect('emergency_track', pk=emergency.id)


@login_required
def emergency_list(request):
    """List of user's emergencies with pagination."""
    emergency_qs = Emergency.objects.filter(victim=request.user).order_by('-created_at')
    paginator = Paginator(emergency_qs, 10)
    page_number = request.GET.get('page')
    emergencies = paginator.get_page(page_number)
    return render(request, 'emergency/list.html', {'emergencies': emergencies})


@login_required
def close_emergency(request, pk):
    emergency = get_object_or_404(Emergency, pk=pk, victim=request.user)
    if request.method == 'POST':
        EmergencyService.close_emergency(emergency)
        messages.success(request, f'Emergency #{emergency.id} has been marked safe and resolved.')
        return redirect('emergency_list')
    # If GET, render confirmation safety check
    return render(request, 'emergency/confirm_close.html', {'emergency': emergency})


@login_required
def guardian_emergencies(request):
    """Responders view nearby/assigned emergencies."""
    if not request.user.can_act_as_helper:
        messages.warning(
            request,
            "Community Helper Dispatch Queue is restricted to verified helpers. "
            "Basic Users have full access to trigger SOS and seek help, but cannot view another citizen's emergency dispatch queue."
        )
        return redirect('verification_status')

    from local_residents.models import LocalResident
    resident = LocalResident.objects.filter(user=request.user, is_verified=True).first()
    active = Emergency.objects.filter(status__in=['ACTIVE', 'ACCEPTED']).order_by('-created_at')
    return render(request, 'emergency/guardian_view.html', {'emergencies': active, 'guardian': resident, 'resident': resident})


@login_required
def accept_emergency(request, pk):
    is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json'

    if not request.user.can_act_as_helper:
        msg = (
            "Permission Denied: Only verified community helpers can accept or respond to citizen SOS emergencies. "
            "Basic Users can seek protection anytime, but must complete Identity Verification to provide community assistance."
        )
        if is_ajax:
            return JsonResponse({'success': False, 'error': msg}, status=403)
        messages.error(request, msg)
        return redirect('verification_status')

    emergency = get_object_or_404(Emergency, pk=pk)
    if emergency.status != 'ACTIVE':
        msg = f'Emergency #{emergency.id} is already {emergency.get_status_display().lower()}.'
        if is_ajax:
            return JsonResponse({'success': True, 'message': msg, 'track_url': f'/emergency/{pk}/track/'})
        messages.info(request, msg)
        return redirect('emergency_track', pk=pk)

    EmergencyService.accept_emergency(emergency, request.user)
    msg = 'You have accepted this emergency. Please proceed to the location.'
    if is_ajax:
        return JsonResponse({'success': True, 'message': msg, 'track_url': f'/emergency/{pk}/track/'})
    messages.success(request, msg)
    return redirect('emergency_track', pk=pk)



def smart_sos_radar(request):
    """
    Returns real-time 3 km emergency assistance zone radar data including:
    - User coordinates
    - 3 km radius indicator
    - Verified nearby platform users & responders
    - Distance, ETA, and privacy-preserved metadata
    """
    try:
        lat = float(request.GET.get('lat', 28.4703))
        lng = float(request.GET.get('lng', 77.4939))
    except (ValueError, TypeError):
        lat = 28.4703
        lng = 77.4939

    try:
        radius_km = float(request.GET.get('radius', 3.0))
    except (ValueError, TypeError):
        radius_km = 3.0

    def calc_distance(lat1, lon1, lat2, lon2):
        r = 6371.0
        d_lat = math.radians(lat2 - lat1)
        d_lon = math.radians(lon2 - lon1)
        a = (math.sin(d_lat / 2) ** 2 +
             math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
             math.sin(d_lon / 2) ** 2)
        return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    helpers = []
    seen_user_ids = set()
    if request.user.is_authenticated:
        seen_user_ids.add(request.user.id)

    from local_residents.models import LocalResident
    from tracking.models import Location
    from django.db.models import Q

    # 1. First, check user's Trusted Contacts (Priority Guardians)
    if request.user.is_authenticated:
        from community.models import TrustedContact
        trusted_contacts = TrustedContact.objects.filter(user=request.user, is_active=True).select_related('contact')
        for tc in trusted_contacts:
            contact_user = tc.contact
            if not contact_user or contact_user.id in seen_user_ids:
                continue

            # Look up live coordinate from LocalResident or latest Location
            c_lat = None
            c_lng = None
            res_obj = getattr(contact_user, 'local_resident_profile', None)
            if res_obj and res_obj.latitude is not None and res_obj.longitude is not None:
                c_lat = res_obj.latitude
                c_lng = res_obj.longitude
            else:
                loc = Location.objects.filter(user=contact_user).order_by('-timestamp').first()
                if loc:
                    c_lat = loc.latitude
                    c_lng = loc.longitude

            if c_lat is not None and c_lng is not None:
                dist = calc_distance(lat, lng, c_lat, c_lng)
                if dist <= radius_km:
                    seen_user_ids.add(contact_user.id)
                    jitter_lat = c_lat + random.uniform(-0.0002, 0.0002)
                    jitter_lng = c_lng + random.uniform(-0.0002, 0.0002)
                    dist_j = round(max(0.01, dist), 2)
                    eta_min = max(1, int(round((dist_j / 4.5) * 60)))
                    c_name = tc.display_name
                    badge = f"Trusted Circle ({tc.get_relation_display()})"
                    helpers.append({
                        "id": f"tc_{contact_user.id}",
                        "resident_id": res_obj.id if res_obj else contact_user.id,
                        "title": f"{c_name} (Trusted Contact)",
                        "name": c_name,
                        "badge": badge,
                        "type": "trusted_contact",
                        "lat": round(jitter_lat, 6),
                        "lng": round(jitter_lng, 6),
                        "distance_km": dist_j,
                        "distance_text": f"{int(dist_j * 1000)} m" if dist_j < 1.0 else f"{dist_j:.1f} km",
                        "eta_minutes": eta_min,
                        "trust_score": 10.0,
                        "is_real": True,
                        "is_trusted_contact": True,
                        "status": "Trusted Contact • Live Online"
                    })

    # 2. Query real verified residents & community guardians from database
    real_residents = LocalResident.objects.select_related('user').filter(
        Q(is_verified=True) |
        Q(is_available=True) |
        Q(user__role__in=['local_resident', 'guardian', 'volunteer', 'citizen', 'security', 'ngo']) |
        Q(user__is_verified=True)
    )

    for res in real_residents:
        if res.user.id in seen_user_ids:
            continue

        c_lat = res.latitude
        c_lng = res.longitude

        # If LocalResident coordinates missing, pull from live Location tracking log
        if c_lat is None or c_lng is None:
            loc = Location.objects.filter(user=res.user).order_by('-timestamp').first()
            if loc:
                c_lat = loc.latitude
                c_lng = loc.longitude
                res.latitude = loc.latitude
                res.longitude = loc.longitude
                res.is_available = True
                try:
                    res.save(update_fields=['latitude', 'longitude', 'is_available'])
                except Exception:
                    pass

        if c_lat is not None and c_lng is not None:
            dist = calc_distance(lat, lng, c_lat, c_lng)
            if dist <= radius_km:
                seen_user_ids.add(res.user.id)
                jitter_lat = c_lat + random.uniform(-0.0002, 0.0002)
                jitter_lng = c_lng + random.uniform(-0.0002, 0.0002)
                dist_j = round(max(0.01, dist), 2)
                eta_min = max(1, int(round((dist_j / 4.5) * 60)))
                badge = res.badge_title or "Verified Community Guardian"
                user_name = res.user.full_name or res.user.username
                helpers.append({
                    "id": f"res_{res.id}",
                    "resident_id": res.id,
                    "title": f"{user_name} ({badge})",
                    "name": user_name,
                    "badge": badge,
                    "type": res.local_resident_type,
                    "lat": round(jitter_lat, 6),
                    "lng": round(jitter_lng, 6),
                    "distance_km": dist_j,
                    "distance_text": f"{int(dist_j * 1000)} m" if dist_j < 1.0 else f"{dist_j:.1f} km",
                    "eta_minutes": eta_min,
                    "trust_score": getattr(res, 'trust_score', 4.9),
                    "is_real": True,
                    "is_trusted_contact": False,
                    "status": "Available & On Standby"
                })

    helpers.sort(key=lambda x: (not x.get("is_trusted_contact", False), x["distance_km"]))
    nearest = helpers[0] if helpers else None

    return JsonResponse({
        "success": True,
        "user_location": {"lat": lat, "lng": lng},
        "radius_km": radius_km,
        "radius_meters": int(radius_km * 1000),
        "total_nearby_users": len(helpers),
        "nearest_responder": {
            "distance_km": nearest["distance_km"] if nearest else 0,
            "distance_text": nearest["distance_text"] if nearest else "N/A",
            "eta_minutes": nearest["eta_minutes"] if nearest else 0,
            "title": nearest["title"] if nearest else "None"
        } if nearest else None,
        "helpers": helpers,
        "police_erss": {
            "name": "Central Police 112 ERSS Dispatch",
            "status": "Armed & Online",
            "emergency_number": "112"
        }
    })
