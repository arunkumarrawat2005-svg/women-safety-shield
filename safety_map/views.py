from django.shortcuts import redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import SafetyReport
from emergency.triage import JevSystemOneTriage


@login_required
def safety_map_view(request):
    """Redirects legacy safety map view to unified Safe Routes & Community Map."""
    return redirect('safe_routes_compare')


@login_required
def submit_report(request):
    """
    Handles submission of community incident/hazard reports and runs System 1 screening
    to catch active threats that require immediate 112 / SOS escalation.
    """
    if request.method == 'POST':
        lat = request.POST.get('latitude')
        lng = request.POST.get('longitude')
        category = request.POST.get('category')
        loc_name = request.POST.get('location_name', '').strip()
        desc = request.POST.get('description', '').strip()
        anon = request.POST.get('is_anonymous') == 'on'

        if lat and lng and category:
            SafetyReport.objects.create(
                user=request.user,
                latitude=float(lat),
                longitude=float(lng),
                location_name=loc_name,
                category=category,
                description=desc,
                is_anonymous=anon,
            )
            screening = JevSystemOneTriage.screen_map_report(desc, selected_category=category)
            if screening.get('is_active_emergency'):
                triage = screening['triage']
                nums = ', '.join(
                    h.get('public_helpline', '')
                    for h in (triage or {}).get('verified_helplines', [])
                    if h.get('public_helpline')
                ) or '112'
                messages.warning(
                    request,
                    f"Urgent threat detected in your report ({triage['category_label']}). "
                    f"Map reports do not dispatch responders automatically — please trigger SOS or dial {nums} immediately if someone is in danger!"
                )
            else:
                messages.success(request, 'Safety hazard report submitted! AI Safe Routes now scores corridors around it.')
        else:
            messages.error(request, 'Please provide category and location for the safety report.')
    return redirect('safe_routes_compare')
