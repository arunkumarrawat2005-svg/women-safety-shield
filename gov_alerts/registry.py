import datetime
from django.utils import timezone
from .models import HelplineRegistry


DEFAULT_HELPLINES = [
    # National India Reference Directory (PDF Page 7)
    {
        'service_id': 'IN-NAT-112',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'police',
        'official_name': 'Integrated Emergency Response Support System (ERSS)',
        'public_helpline': '112',
        'coverage_area': 'Pan-India',
        'source_url': 'https://www.mha.gov.in/emergency-response-support-system-erss',
        'note': 'Primary emergency number; call directly for immediate danger.',
    },
    {
        'service_id': 'IN-NAT-101',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'fire_rescue',
        'official_name': 'National Fire Services',
        'public_helpline': '101',
        'coverage_area': 'Pan-India (varies locally; 112 unified)',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Fire suppression and trapped rescue.',
    },
    {
        'service_id': 'IN-NAT-1906',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'fire_rescue',
        'official_name': 'LPG Gas Leakage Emergency Helpline',
        'public_helpline': '1906',
        'coverage_area': 'Pan-India',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'For LPG / gas leakage emergencies.',
    },
    {
        'service_id': 'IN-NAT-108',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'ambulance_medical',
        'official_name': 'Emergency Ambulance & Medical Response',
        'public_helpline': '108',
        'coverage_area': 'Pan-India (also 102 in select districts)',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Emergency medical assessment and trauma transport.',
    },
    {
        'service_id': 'IN-NAT-181',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'women_support',
        'official_name': 'Women Helpline (Abuse / Domestic Distress)',
        'public_helpline': '181',
        'coverage_area': 'Pan-India',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Women in distress; verify district routing.',
    },
    {
        'service_id': 'IN-NAT-1091',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'women_support',
        'official_name': 'Women in Distress Helpline',
        'public_helpline': '1091',
        'coverage_area': 'Pan-India',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Police women assistance desk.',
    },
    {
        'service_id': 'IN-NAT-1098',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'child_protection',
        'official_name': 'CHILDLINE India (Child Protection)',
        'public_helpline': '1098',
        'coverage_area': 'Pan-India',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Child safeguarding and rescue.',
    },
    {
        'service_id': 'IN-NAT-1073',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'traffic_police',
        'official_name': 'Road Accident & Highway Helpline',
        'public_helpline': '1073',
        'coverage_area': 'Pan-India (check local availability; 112 unified)',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Road collision response.',
    },
    {
        'service_id': 'IN-NAT-1070',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'disaster_management',
        'official_name': 'State / National Disaster Relief Control',
        'public_helpline': '1070',
        'coverage_area': 'State Emergency Operations Centers',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Flood, quake, and mass evacuation coordination.',
    },
    {
        'service_id': 'IN-NAT-139',
        'state': 'India (National)',
        'district': 'All Districts',
        'department_key': 'railway_police',
        'official_name': 'Railway Passenger Assistance / Security',
        'public_helpline': '139',
        'coverage_area': 'Indian Railways',
        'source_url': 'https://www.india.gov.in/directory/helpline',
        'note': 'Not a substitute for 112 in immediate life danger.',
    },
    # Uttar Pradesh Reference Directory (PDF Page 7)
    {
        'service_id': 'IN-UP-1090',
        'state': 'Uttar Pradesh',
        'district': 'All Districts',
        'department_key': 'women_support',
        'official_name': 'UP Women Power Line',
        'public_helpline': '1090',
        'coverage_area': 'Uttar Pradesh (incl. Gautam Buddha Nagar / NCR)',
        'source_url': 'https://uppolice.gov.in/article/en/helpline',
        'note': 'Dedicated UP Police women stalking/harassment helpline.',
    },
    {
        'service_id': 'IN-UP-1077',
        'state': 'Uttar Pradesh',
        'district': 'Gautam Buddha Nagar',
        'department_key': 'disaster_management',
        'official_name': 'District Disaster Control Room',
        'public_helpline': '1077',
        'coverage_area': 'District-specific UP Control Room',
        'source_url': 'https://rahat.up.nic.in/faqs.aspx',
        'note': 'Verify district disaster control status before dispatch.',
    },
]


def ensure_default_helplines():
    """Idempotently ensure verified baseline India & UP contacts exist in DB."""
    today = timezone.localdate()
    next_review = today + datetime.timedelta(days=90)
    for row in DEFAULT_HELPLINES:
        HelplineRegistry.objects.get_or_create(
            service_id=row['service_id'],
            defaults={
                'state': row['state'],
                'district': row['district'],
                'department_key': row['department_key'],
                'official_name': row['official_name'],
                'public_helpline': row['public_helpline'],
                'coverage_area': row['coverage_area'],
                'source_url': row['source_url'],
                'last_verified_date': today,
                'next_review_date': next_review,
                'note': row['note'],
                'is_active': True,
            },
        )


def resolve_region_from_coords(latitude, longitude):
    """
    Deterministic bounding-box resolution from GPS to Indian State/District.
    Never uses AI to invent locations or phone numbers.
    """
    if latitude is None or longitude is None:
        return ('India (National)', 'All Districts', 'unverified_gps')

    lat = float(latitude)
    lng = float(longitude)

    # Gautam Buddha Nagar / Greater Noida / Noida (UP NCR)
    if 28.35 <= lat <= 28.72 and 77.28 <= lng <= 77.72:
        return ('Uttar Pradesh', 'Gautam Buddha Nagar', 'gps_verified_bbox')
    # Broader Delhi NCR
    if 28.40 <= lat <= 28.89 and 76.85 <= lng <= 77.35:
        return ('Delhi', 'New Delhi / NCR', 'gps_verified_bbox')
    # Broad Uttar Pradesh bounding box
    if 23.80 <= lat <= 30.45 and 77.05 <= lng <= 84.65:
        return ('Uttar Pradesh', 'All Districts', 'gps_verified_bbox')
    # Mumbai / Maharashtra pilot bbox
    if 18.85 <= lat <= 19.35 and 72.75 <= lng <= 73.05:
        return ('Maharashtra', 'Mumbai', 'gps_verified_bbox')

    return ('India (National)', 'All Districts', 'gps_national_fallback')


def lookup_verified_helplines(latitude, longitude, department_keys):
    """
    Returns verified official helplines from HelplineRegistry matching the resolved
    state/district and requested department keys. Always keeps 112 available.
    """
    try:
        ensure_default_helplines()
    except Exception:
        # In early test/migration edge cases, return deterministic national fallback
        return [
            {
                'service_id': 'IN-NAT-112',
                'public_helpline': '112',
                'official_name': 'Integrated Emergency Response Support System (ERSS)',
                'department_key': 'police',
                'state': 'India (National)',
                'district': 'All Districts',
            }
        ]

    state, district, _ = resolve_region_from_coords(latitude, longitude)
    keys = list(dict.fromkeys(['police'] + list(department_keys or [])))

    qs = HelplineRegistry.objects.filter(
        is_active=True,
        department_key__in=keys,
        state__in=[state, 'India (National)'],
    )

    seen_numbers = set()
    results = []
    # Prefer state/district specific entries before pan-India fallback
    ordered = sorted(
        qs,
        key=lambda item: (
            0 if item.district == district else (1 if item.state == state else 2),
            keys.index(item.department_key) if item.department_key in keys else 99,
            item.public_helpline,
        ),
    )

    for entry in ordered:
        if entry.public_helpline in seen_numbers:
            continue
        seen_numbers.add(entry.public_helpline)
        results.append({
            'service_id': entry.service_id,
            'public_helpline': entry.public_helpline,
            'official_name': entry.official_name,
            'department_key': entry.department_key,
            'state': entry.state,
            'district': entry.district,
            'source_url': entry.source_url,
            'note': entry.note,
        })
    return results
