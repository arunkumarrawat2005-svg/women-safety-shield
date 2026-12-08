import logging
import time
import requests
from django.conf import settings
from django.utils import timezone
from gov_alerts.registry import lookup_verified_helplines, resolve_region_from_coords

logger = logging.getLogger(__name__)


# Finalized 10 Physical SOS Categories (Cybercrime intentionally excluded)
PHYSICAL_CATEGORY_DEFINITIONS = {
    'active_violence_assault': {
        'label': 'Active Attack / Physical Violence',
        'neutral_phrase': 'Reported possible active physical threat or violence',
        'lead_department': 'police',
        'supporting_departments': ['women_support', 'ambulance_medical', 'child_protection'],
        'priority_org_types': ['hospital', 'college', 'company', 'ngo'],
        'resident_risk_tier': 'HIGH_RISK_ATTACK',
        'resident_badge': 'HIGH RISK — POSSIBLE ACTIVE VIOLENCE',
        'resident_safe_goal': (
            'Do NOT confront attacker or put yourself in harm\'s way. '
            'Police 112 is dispatched. Safe options: witness from a secure distance, '
            'offer a locked Safe Haven shelter, keep 112 updated, or Decline.'
        ),
        'trusted_circle_note': 'Active danger reported. Do NOT confront attackers alone; coordinate directly with 112.',
    },
    'fire_gas_collapse': {
        'label': 'Fire / Gas Leak / Structural Hazard',
        'neutral_phrase': 'Reported possible fire, gas leak, or structural entrapment',
        'lead_department': 'fire_rescue',
        'supporting_departments': ['police', 'ambulance_medical', 'disaster_management'],
        'priority_org_types': ['hospital', 'government'],
        'resident_risk_tier': 'SCENE_HAZARD',
        'resident_badge': 'SCENE HAZARD — FIRE / GAS / COLLAPSE RISK',
        'resident_safe_goal': (
            'Do NOT enter smoke, electrical/gas leaks, or unstable structures. '
            'Fire 101 & Police 112 notified. Help clear access roads / guide safe evacuation outside, or Decline.'
        ),
        'trusted_circle_note': 'Fire or structural hazard reported. Stay clear of active danger perimeter.',
    },
    'road_accident': {
        'label': 'Road Accident / Traffic Collision',
        'neutral_phrase': 'Reported possible road collision or traffic injury',
        'lead_department': 'traffic_police',
        'supporting_departments': ['ambulance_medical', 'police', 'fire_rescue'],
        'priority_org_types': ['hospital', 'government'],
        'resident_risk_tier': 'CAUTION_ROAD',
        'resident_badge': 'TRAFFIC / ROAD COLLISION CAUTION',
        'resident_safe_goal': (
            'Beware moving traffic, fuel spills, or trapped vehicles (Fire/Ambulance/Traffic Police alerted). '
            'If roadside is safe and you hold First Aid training, assist visibly until 108 arrives, or Decline.'
        ),
        'trusted_circle_note': 'Road collision alert. Live GPS shared; Ambulance 108 & Police notified.',
    },
    'medical_emergency': {
        'label': 'Medical Emergency (Non-Violent)',
        'neutral_phrase': 'Reported possible urgent medical crisis',
        'lead_department': 'ambulance_medical',
        'supporting_departments': ['police'],
        'priority_org_types': ['hospital', 'ngo'],
        'resident_risk_tier': 'SAFE_AID',
        'resident_badge': 'SAFE INTERVENTION — FIRST AID NEEDED',
        'resident_safe_goal': (
            'Reported non-violent medical crisis (Ambulance 108 notified). '
            'First Aid trained citizens: check surroundings, stay with victim in open public view until medical help arrives.'
        ),
        'trusted_circle_note': 'Medical crisis reported. Ambulance 108 alert logged; nearest hospital notified.',
    },
    'domestic_violence': {
        'label': 'Domestic Abuse / Indoor Conflict',
        'neutral_phrase': 'Reported possible indoor domestic violence or coercion',
        'lead_department': 'police',
        'supporting_departments': ['women_support', 'child_protection', 'ambulance_medical'],
        'priority_org_types': ['ngo', 'hospital', 'government'],
        'resident_risk_tier': 'CAUTIOUS_DOMESTIC',
        'resident_badge': 'CAUTIOUS — PRIVATE INDOOR CONFLICT',
        'resident_safe_goal': (
            'Police 112 & Women Helpline 181 dispatched. Do NOT enter private residence or escalate indoor dispute. '
            'Offer outdoor Safe Haven refuge only if victim steps outside, or Decline.'
        ),
        'trusted_circle_note': 'Indoor distress reported. Police 112 & Women Support 181 dispatched.',
    },
    'stalking_harassment': {
        'label': 'Stalking / Street Harassment',
        'neutral_phrase': 'Reported possible stalking or street harassment',
        'lead_department': 'police',
        'supporting_departments': ['women_support'],
        'priority_org_types': ['college', 'company', 'ngo', 'hospital'],
        'resident_risk_tier': 'CAUTION_STALKING',
        'resident_badge': 'CAUTION — REPORTED FOLLOWING / HARASSMENT',
        'resident_safe_goal': (
            'Police 112 & Women Power Line 1090/1091 alerted. Avoid solo confrontation. '
            'Provide visible public presence from a safe distance or open a well-lit Safe Haven door, or Decline.'
        ),
        'trusted_circle_note': 'Harassment/following alert. Stay on call and guide towards a lit Safe Haven.',
    },
    'disaster_mass_hazard': {
        'label': 'Disaster / Flood / Mass Hazard',
        'neutral_phrase': 'Reported possible flood, quake, or large-scale hazard',
        'lead_department': 'disaster_management',
        'supporting_departments': ['fire_rescue', 'ambulance_medical', 'police'],
        'priority_org_types': ['government', 'hospital', 'ngo'],
        'resident_risk_tier': 'SCENE_HAZARD',
        'resident_badge': 'DISASTER HAZARD — PRO DISPATCH ACTIVE',
        'resident_safe_goal': (
            'District Disaster Control (1077/1070) & Fire alerted. '
            'Only offer dry Safe Haven shelter or supplies if your location is verified safe; otherwise evacuate/Decline.'
        ),
        'trusted_circle_note': 'Disaster alert triggered. Coordinate evacuation & shelter outside hazard zones.',
    },
    'railway_emergency': {
        'label': 'Railway / Station / Track Emergency',
        'neutral_phrase': 'Reported possible railway premise or track emergency',
        'lead_department': 'railway_police',
        'supporting_departments': ['police', 'fire_rescue', 'ambulance_medical', 'child_protection'],
        'priority_org_types': ['hospital', 'government'],
        'resident_risk_tier': 'SCENE_HAZARD',
        'resident_badge': 'RAILWAY / TRACK HAZARD — KEEP CLEAR',
        'resident_safe_goal': (
            'Railway 139 & Police 112 notified. NEVER step onto active railway tracks. '
            'Assist only on safe public station concourses or Decline.'
        ),
        'trusted_circle_note': 'Railway emergency alert logged with 139 / RPF & Police 112.',
    },
    'stranded_escort': {
        'label': 'Stranded / Safe Escort Request',
        'neutral_phrase': 'Reported user feeling unsafe or needing escort (no active attack reported)',
        'lead_department': 'women_support',
        'supporting_departments': ['police'],
        'priority_org_types': ['college', 'company', 'ngo'],
        'resident_risk_tier': 'SAFE_ESCORT',
        'resident_badge': 'SAFE ESCORT REQUEST — PUBLIC PRESENCE',
        'resident_safe_goal': (
            'No weapon or active violence reported (112 logged on Standby). '
            'Verified citizens/security: provide calm public accompaniment to a lit Safe Haven or transit point, or Decline.'
        ),
        'trusted_circle_note': 'Escort/stranded request shared with live GPS. Stay reachable by phone.',
    },
    'uncertain_general': {
        'label': 'Silent / General Emergency SOS',
        'neutral_phrase': 'Unclassified distress trigger (potential high-risk emergency)',
        'lead_department': 'police',
        'supporting_departments': ['women_support', 'ambulance_medical'],
        'priority_org_types': ['hospital', 'college', 'company', 'ngo'],
        'resident_risk_tier': 'CAUTION_UNKNOWN',
        'resident_badge': 'UNKNOWN THREAT LEVEL — PROCEED WITH CAUTION',
        'resident_safe_goal': (
            'Silent or unclear SOS: an attacker or hazard may be present. Police 112 notified. '
            'Do NOT enter blind danger; choose safe distance watch, open Safe Haven refuge, or Decline.'
        ),
        'trusted_circle_note': 'Emergency SOS triggered without details. Call victim & coordinate with Police 112.',
    },
}


# Bilingual English + Hinglish heuristic lexicon for deterministic <5ms fallback
_FALLBACK_KEYWORDS = {
    'active_violence_assault': [
        'attack', 'assault', 'weapon', 'knife', 'gun', 'pistol', 'kidnap', 'abduct',
        'murder', 'kill', 'rape', 'acid', 'mob', 'riot', 'robbery', 'snatch', 'beat',
        'chaku', 'bandook', 'hamla', 'mar raha', 'maar', 'bachao', 'uthake', 'danger',
        'fighting', 'hit me', 'grabbed', 'trafficking',
    ],
    'fire_gas_collapse': [
        'fire', 'smoke', 'burn', 'explosion', 'blast', 'lpg', 'gas leak', 'cylinder',
        'transformer', 'electric', 'short circuit', 'collapse', 'trapped in lift',
        'trapped in building', 'drowning', 'chemical', 'aag', 'dhua', 'gas', 'lift',
    ],
    'road_accident': [
        'accident', 'crash', 'collision', 'hit and run', 'hit-and-run', 'car hit',
        'bike hit', 'truck', 'highway', 'traffic', 'road', 'trapped under', 'pedestrian',
        'takkar', 'gaadi',
    ],
    'medical_emergency': [
        'heart attack', 'chest pain', 'stroke', 'unconscious', 'faint', 'seizure',
        'breathing', 'bleeding', 'poison', 'overdose', 'allergic', 'pregnant', 'labor',
        'childbirth', 'suicide', 'self-harm', 'heatstroke', 'injured', 'medical',
        'ambulance', 'doctor', 'hospital', 'behosh', 'khoon', 'saans', 'dard',
    ],
    'domestic_violence': [
        'domestic', 'husband', 'in-laws', 'dowry', 'spouse', 'family violence',
        'locked me in', 'beating at home', 'pati', 'sasural', 'dahej', 'ghar',
    ],
    'stalking_harassment': [
        'stalking', 'following me', 'chasing', 'harass', 'eve teasing', 'eve-teasing',
        'teasing', 'workplace harassment', 'catcall', 'peecha', 'picha', 'chedkhani',
        'gande', 'creepy man',
    ],
    'disaster_mass_hazard': [
        'flood', 'earthquake', 'landslide', 'cyclone', 'storm', 'building collapsed',
        'waterlogging', 'disaster', 'badh', 'bhukamp',
    ],
    'railway_emergency': [
        'train', 'railway', 'track', 'station', 'coach', 'platform', 'derail',
        'rpf', 'grp', 'metro track', 'patri',
    ],
    'stranded_escort': [
        'stranded', 'alone', 'late night', 'dark', 'no cab', 'no auto', 'battery',
        'escort', 'walk home', 'scared', 'akeli', 'raat', 'andhera', 'unsafe area',
    ],
}


class JevSystemOneTriage:
    """
    System 1 Reflex Classifier powered by TypeSafe AI Jev (/v1/systemone, jev-latest)
    with instant <5ms English + Hinglish deterministic fallback and strict PDF safety rules.
    """

    CONFIDENCE_HUMAN_REVIEW_THRESHOLD = 0.65

    @classmethod
    def classify(
        cls,
        description='',
        trigger_type='button',
        latitude=None,
        longitude=None,
        nearby_org_types=None,
        location_source='browser_gps',
    ):
        t0 = time.perf_counter()
        raw_text = (description or '').strip()
        is_generic_placeholder = raw_text.lower() in (
            '',
            'instant sos trigger from shield dashboard',
            'quick sos',
            'sos triggered',
        )

        # Manual silent hold SOS with no description stays uncertain fail-safe (never blocked)
        has_user_context = bool(raw_text) and not is_generic_placeholder

        api_key = getattr(settings, 'TYPESAFE_API_KEY', '') or ''
        result = None

        if api_key and has_user_context:
            result = cls._call_jev_api(
                api_key=api_key,
                raw_text=raw_text,
                trigger_type=trigger_type,
                latitude=latitude,
                longitude=longitude,
                nearby_org_types=nearby_org_types or [],
            )

        if result is None:
            result = cls._deterministic_fallback(
                raw_text=raw_text if has_user_context else '',
                trigger_type=trigger_type,
                has_user_context=has_user_context,
            )

        latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
        return cls._assemble_packet(
            raw_result=result,
            caller_original_text=raw_text,
            trigger_type=trigger_type,
            latitude=latitude,
            longitude=longitude,
            location_source=location_source,
            latency_ms=latency_ms,
        )

    @classmethod
    def _call_jev_api(cls, api_key, raw_text, trigger_type, latitude, longitude, nearby_org_types):
        url = getattr(settings, 'TYPESAFE_SYSTEMONE_URL', 'https://api.typesafe.ai/v1/systemone')
        model = getattr(settings, 'JEV_MODEL', 'jev-latest')
        timeout = getattr(settings, 'JEV_TIMEOUT_SECONDS', 1.5)

        state = {
            'caller_text': raw_text,
            'trigger_type': trigger_type,
            'local_hour': timezone.localtime().hour,
            'nearby_org_types': list(nearby_org_types),
            'has_coords': latitude is not None and longitude is not None,
        }

        questions = {
            'incident_category': {
                'type': 'choice',
                'instructions': 'Select the single best physical safety emergency category for this report.',
                'criteria': {
                    k: v['label'] for k, v in PHYSICAL_CATEGORY_DEFINITIONS.items()
                },
            },
            'severity': {
                'type': 'score',
                'instructions': 'Rate emergency urgency from 1 (Medium), 2 (High), to 3 (Critical life safety).',
                'levels': {
                    '1': 'Medium — Stranded / Escort / Non-violent monitoring',
                    '2': 'High — Harassment, stalking, non-critical injury, missing risk',
                    '3': 'Critical — Attack, weapon, fire, heart attack, severe trauma, trapped, disaster',
                },
            },
            'needs_police': {'type': 'noul', 'instructions': 'Does this require Police 112 response?'},
            'needs_ambulance': {'type': 'noul', 'instructions': 'Is medical care, bleeding, unconsciousness, or ambulance needed?'},
            'needs_fire_rescue': {'type': 'noul', 'instructions': 'Is there fire, smoke, gas leak, explosion, collapse, or someone trapped?'},
            'needs_women_support': {'type': 'noul', 'instructions': 'Should Women Helpline (181/1090/1091) or NGO support be included?'},
            'needs_child_protection': {'type': 'noul', 'instructions': 'Is a child or minor reported missing, abandoned, or at risk?'},
            'needs_traffic_police': {'type': 'noul', 'instructions': 'Does this involve a road collision, hit-and-run, or traffic hazard?'},
            'needs_disaster_control': {'type': 'noul', 'instructions': 'Is this a flood, earthquake, landslide, or large-scale disaster?'},
            'needs_railway_police': {'type': 'noul', 'instructions': 'Did this happen on a train, railway station, or railway tracks?'},
            'has_attack_or_weapon_risk': {'type': 'noul', 'instructions': 'Could a citizen responder face violence, an attacker, or weapons?'},
            'has_physical_scene_hazard': {'type': 'noul', 'instructions': 'Is there fire, gas, electrical, structural, highway-trap, or track danger?'},
            'is_indoor_domestic': {'type': 'noul', 'instructions': 'Is this an indoor domestic or family violence dispute?'},
        }

        try:
            resp = requests.post(
                url,
                headers={
                    'Authorization': f'Bearer {api_key}',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': model,
                    'state': state,
                    'questions': questions,
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                logger.warning(f"[JevSystemOne] HTTP {resp.status_code} fallback activated")
                return None

            data = resp.json()
            cat_block = data.get('incident_category') or data.get('choices', {}).get('incident_category') or {}
            sev_block = data.get('severity') or data.get('scores', {}).get('severity') or {}
            nouls = data.get('nouls', {})

            def _noul(name):
                blk = data.get(name) or nouls.get(name) or {}
                return float(blk.get('noul', 0.0))

            cat_key = cat_block.get('choice', 'uncertain_general')
            if cat_key not in PHYSICAL_CATEGORY_DEFINITIONS:
                cat_key = 'uncertain_general'
            conf = float(cat_block.get('confidence', 0.72))

            sev_raw = str(sev_block.get('score', '3')).strip()
            sev_map = {'1': 'MEDIUM', '2': 'HIGH', '3': 'CRITICAL'}
            severity = sev_map.get(sev_raw, 'CRITICAL')

            return {
                'engine': 'jev_system1',
                'category': cat_key,
                'confidence': round(conf, 2),
                'severity': severity,
                'noul_probs': {
                    'police': _noul('needs_police'),
                    'ambulance_medical': _noul('needs_ambulance'),
                    'fire_rescue': _noul('needs_fire_rescue'),
                    'women_support': _noul('needs_women_support'),
                    'child_protection': _noul('needs_child_protection'),
                    'traffic_police': _noul('needs_traffic_police'),
                    'disaster_management': _noul('needs_disaster_control'),
                    'railway_police': _noul('needs_railway_police'),
                    'has_attack_or_weapon_risk': _noul('has_attack_or_weapon_risk'),
                    'has_physical_scene_hazard': _noul('has_physical_scene_hazard'),
                    'is_indoor_domestic': _noul('is_indoor_domestic'),
                },
            }
        except Exception as exc:
            logger.warning(f"[JevSystemOne] API call fallback triggered: {exc}")
            return None

    @classmethod
    def _deterministic_fallback(cls, raw_text, trigger_type, has_user_context):
        text_lower = raw_text.lower()
        if not has_user_context:
            return {
                'engine': 'deterministic_fallback',
                'category': 'uncertain_general',
                'confidence': 0.45,
                'severity': 'CRITICAL',
                'noul_probs': {
                    'police': 0.99,
                    'ambulance_medical': 0.55,
                    'fire_rescue': 0.15,
                    'women_support': 0.75,
                    'child_protection': 0.05,
                    'traffic_police': 0.10,
                    'disaster_management': 0.05,
                    'railway_police': 0.05,
                    'has_attack_or_weapon_risk': 0.70,
                    'has_physical_scene_hazard': 0.30,
                    'is_indoor_domestic': 0.10,
                },
            }

        scores = {}
        for cat, keywords in _FALLBACK_KEYWORDS.items():
            hits = sum(1 for kw in keywords if kw in text_lower)
            if hits:
                scores[cat] = hits

        if not scores:
            return {
                'engine': 'deterministic_fallback',
                'category': 'uncertain_general',
                'confidence': 0.52,
                'severity': 'HIGH',
                'noul_probs': {
                    'police': 0.90,
                    'ambulance_medical': 0.40,
                    'fire_rescue': 0.10,
                    'women_support': 0.70,
                    'child_protection': 0.05,
                    'traffic_police': 0.10,
                    'disaster_management': 0.05,
                    'railway_police': 0.05,
                    'has_attack_or_weapon_risk': 0.65,
                    'has_physical_scene_hazard': 0.20,
                    'is_indoor_domestic': 0.05,
                },
            }

        # Pick top scoring category
        best_cat = max(scores.items(), key=lambda item: item[1])[0]
        top_hits = scores[best_cat]
        conf = min(0.95, 0.72 + 0.07 * min(top_hits, 3))

        # Detect multi-department flags (PDF Page 6 multi-service rule)
        has_injury = any(w in text_lower for w in ('bleed', 'blood', 'injur', 'unconscious', 'heart', 'khoon', 'behosh', 'pain', 'acid', 'burn'))
        has_fire = any(w in text_lower for w in ('fire', 'smoke', 'gas', 'lpg', 'trapped', 'collapse', 'aag', 'blast'))
        has_child = any(w in text_lower for w in ('child', 'kid', 'minor', 'baccha', 'baby', 'girl child'))
        has_rail = any(w in text_lower for w in ('train', 'railway', 'station', 'track', 'patri'))
        has_attack = best_cat in ('active_violence_assault', 'stalking_harassment') or any(
            w in text_lower for w in ('weapon', 'knife', 'gun', 'attack', 'chaku', 'hit me', 'assault', 'kidnap')
        )
        is_domestic = best_cat == 'domestic_violence'

        sev = 'CRITICAL'
        if best_cat == 'stranded_escort' and not has_attack and not has_injury:
            sev = 'MEDIUM'
        elif best_cat == 'stalking_harassment' and not has_attack and 'weapon' not in text_lower:
            sev = 'HIGH'

        noul_probs = {
            'police': 0.95 if best_cat != 'stranded_escort' else 0.45,
            'ambulance_medical': 0.92 if (best_cat in ('medical_emergency', 'road_accident') or has_injury or has_fire) else 0.15,
            'fire_rescue': 0.94 if (best_cat == 'fire_gas_collapse' or has_fire or 'trapped' in text_lower) else 0.10,
            'women_support': 0.90 if best_cat in ('active_violence_assault', 'domestic_violence', 'stalking_harassment', 'stranded_escort') else 0.25,
            'child_protection': 0.88 if has_child else 0.05,
            'traffic_police': 0.92 if best_cat == 'road_accident' else 0.10,
            'disaster_management': 0.93 if best_cat == 'disaster_mass_hazard' else 0.05,
            'railway_police': 0.94 if (best_cat == 'railway_emergency' or has_rail) else 0.05,
            'has_attack_or_weapon_risk': 0.90 if has_attack else 0.10,
            'has_physical_scene_hazard': 0.90 if (has_fire or best_cat in ('disaster_mass_hazard', 'railway_emergency') or 'trapped' in text_lower) else 0.15,
            'is_indoor_domestic': 0.90 if is_domestic else 0.05,
        }

        return {
            'engine': 'deterministic_fallback',
            'category': best_cat,
            'confidence': round(conf, 2),
            'severity': sev,
            'noul_probs': noul_probs,
        }

    @classmethod
    def _assemble_packet(
        cls,
        raw_result,
        caller_original_text,
        trigger_type,
        latitude,
        longitude,
        location_source,
        latency_ms,
    ):
        cat = raw_result['category']
        cfg = PHYSICAL_CATEGORY_DEFINITIONS.get(cat, PHYSICAL_CATEGORY_DEFINITIONS['uncertain_general'])
        confidence = float(raw_result['confidence'])
        noul = raw_result['noul_probs']

        # Gather multi-department routing above 0.55 threshold
        dept_keys = [cfg['lead_department']]
        for dk in (
            'police',
            'ambulance_medical',
            'fire_rescue',
            'women_support',
            'child_protection',
            'traffic_police',
            'disaster_management',
            'railway_police',
        ):
            if noul.get(dk, 0.0) >= 0.55 and dk not in dept_keys:
                dept_keys.append(dk)
        for sup in cfg['supporting_departments']:
            if sup not in dept_keys and (cat != 'stranded_escort' or sup == 'women_support'):
                pass  # explicit noul threshold or lead-only keeps escort non-spammy

        # Ensure PDF Page 3 Rule: immediate danger or uncertain cases ALWAYS keep police 112
        human_review_required = confidence < cls.CONFIDENCE_HUMAN_REVIEW_THRESHOLD or cat == 'uncertain_general'
        if human_review_required and 'police' not in dept_keys:
            dept_keys.insert(0, 'police')

        # Hazards list for structured display
        hazards = []
        if noul.get('has_attack_or_weapon_risk', 0.0) >= 0.55:
            hazards.append('Possible active attacker / violence / weapon risk')
        if noul.get('has_physical_scene_hazard', 0.0) >= 0.55:
            hazards.append('Physical scene hazard (fire / gas / traffic trap / tracks / collapse)')
        if noul.get('is_indoor_domestic', 0.0) >= 0.55:
            hazards.append('Private indoor domestic conflict')
        if noul.get('ambulance_medical', 0.0) >= 0.55:
            hazards.append('Reported injury / urgent medical need')
        if noul.get('child_protection', 0.0) >= 0.55:
            hazards.append('Child / minor potentially at risk')

        state, district, gps_source = resolve_region_from_coords(latitude, longitude)
        helplines = lookup_verified_helplines(latitude, longitude, dept_keys)

        # Build safe neutral summary (PDF Page 6: never declare guilt)
        dept_readable = ', '.join(d.replace('_', ' ').title() for d in dept_keys)
        neutral_summary = (
            f"{cfg['neutral_phrase']} (Severity: {raw_result['severity']}, "
            f"Model Confidence: {int(confidence * 100)}%). "
            f"Recommended services: {dept_readable}."
        )

        # Determine responder skill focus & role choices for Local Residents
        if cat in ('medical_emergency', 'road_accident'):
            priority_resident_skill = 'First Aid'
            allowed_choices = [
                ('first_aid', 'Assist with First Aid (Scene Safe)'),
                ('witness_safe', 'Stay Visible & Wait for 108'),
                ('decline_unsafe', 'Decline — Unsafe / Unavailable'),
            ]
        elif cat == 'stranded_escort':
            priority_resident_skill = 'Night Watch'
            allowed_choices = [
                ('safe_escort', 'Provide Safe Public Escort'),
                ('safe_haven_door', 'Offer Verified Safe Haven'),
                ('decline_unsafe', 'Decline — Unavailable'),
            ]
        else:
            priority_resident_skill = 'Safe Haven Room'
            allowed_choices = [
                ('safe_haven_door', 'Open Locked Safe Haven Shelter'),
                ('witness_safe', 'Witness Safely From Distance / Call 112'),
                ('decline_unsafe', 'Decline — Too Hazardous / Unavailable'),
            ]

        is_domestic = noul.get('is_indoor_domestic', 0.0) >= 0.55 or cat == 'domestic_violence'
        police_dispatch_status = 'STANDBY' if (cat == 'stranded_escort' and noul.get('police', 0.0) < 0.65) else 'DISPATCHED'

        return {
            'engine': raw_result['engine'],
            'latency_ms': latency_ms,
            'emergency_type': cat,
            'category_label': cfg['label'],
            'neutral_summary': neutral_summary,
            'caller_original_text': caller_original_text or '(Silent SOS / Hold Trigger)',
            'severity': raw_result['severity'],
            'confidence': confidence,
            'confidence_pct': int(round(confidence * 100)),
            'human_review_required': human_review_required,
            'lead_department': cfg['lead_department'],
            'recommended_departments': dept_keys,
            'police_dispatch_status': police_dispatch_status,
            'priority_org_types': cfg['priority_org_types'],
            'hazards': hazards,
            'noul_probs': noul,
            'verified_helplines': helplines,
            'region': {'state': state, 'district': district, 'location_source': location_source or gps_source},
            'resident_risk_tier': cfg['resident_risk_tier'],
            'resident_badge': cfg['resident_badge'],
            'resident_safe_goal': cfg['resident_safe_goal'],
            'resident_allowed_choices': allowed_choices,
            'priority_resident_skill': priority_resident_skill,
            'trusted_circle_note': cfg['trusted_circle_note'],
            'exclude_spouse_contact': is_domestic,
        }

    @classmethod
    def screen_map_report(cls, description, selected_category=''):
        """
        Screens community map hazard reports so an accidental report of a live attack
        prompts immediate SOS / 112 escalation.
        """
        text = (description or '').strip()
        if not text:
            return {'is_active_emergency': False, 'triage': None}
        lowered = text.lower()
        live_cues = (
            'right now', 'happening now', 'currently', 'chasing', 'attacking',
            'bleeding', 'fire', 'trapped', 'kidnap', 'bachao', 'abhi',
        )
        triage = cls.classify(description=text, trigger_type='map_report')
        is_urgent = (
            any(c in lowered for c in live_cues)
            or triage['emergency_type'] in ('active_violence_assault', 'fire_gas_collapse', 'road_accident')
        )
        return {'is_active_emergency': is_urgent, 'triage': triage}
