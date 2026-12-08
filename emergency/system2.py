import logging
import requests
from django.conf import settings

logger = logging.getLogger(__name__)


class SystemTwoCoPilot:
    """
    System 2 Deep Analysis Engine (Gemini 4 Hydrogen via Interactions API, store=False)
    with deterministic neutral fallback.
    NEVER runs synchronously inside SOS dispatch path (0 ms delay on 112 / alerts).
    """

    @classmethod
    def _call_gemini(cls, prompt_text):
        api_key = getattr(settings, 'GEMINI_API_KEY', '') or ''
        model = getattr(settings, 'SYSTEM2_MODEL', 'gemini-4-hydrogen')
        timeout = getattr(settings, 'SYSTEM2_TIMEOUT_SECONDS', 4.0)
        if not api_key:
            return None

        # 1. Prefer official google-genai SDK if installed
        try:
            from google import genai
            client = genai.Client(api_key=api_key)
            interaction = client.interactions.create(
                model=model,
                input=prompt_text,
                store=False,
            )
            if getattr(interaction, 'output_text', None):
                return interaction.output_text.strip()
        except ImportError:
            pass
        except Exception as exc:
            logger.warning(f"[System2] google-genai SDK call fallback: {exc}")

        # 2. Clean REST fallback to Interactions API
        try:
            resp = requests.post(
                'https://generativelanguage.googleapis.com/v1beta/interactions',
                headers={
                    'Content-Type': 'application/json',
                    'x-goog-api-key': api_key,
                },
                json={
                    'model': model,
                    'input': prompt_text,
                    'store': False,
                },
                timeout=timeout,
            )
            if resp.status_code == 200:
                payload = resp.json()
                # Extract trailing model_output text cleanly
                steps = payload.get('steps') or []
                texts = []
                for step in reversed(steps):
                    if step.get('type') == 'model_output':
                        for part in step.get('content', []):
                            if part.get('type') == 'text' and part.get('text'):
                                texts.append(part['text'])
                        if texts:
                            return '\n'.join(reversed(texts)).strip()
                if payload.get('output_text'):
                    return str(payload['output_text']).strip()
        except Exception as exc:
            logger.warning(f"[System2] Interactions REST fallback triggered: {exc}")

        return None

    @classmethod
    def generate_police_handoff_brief(cls, emergency, save_to_emergency=True):
        """
        Job 1: Post-dispatch neutral control-room & police handoff summary.
        Enforces PDF Page 6 rule: never accuse, convict, or invent facts/phone numbers.
        """
        triage = getattr(emergency, 'triage_payload', None) or {}
        events = list(emergency.events.order_by('timestamp').values_list('event_name', 'description', 'timestamp'))
        timeline_str = '; '.join(
            f"[{ts.strftime('%H:%M:%S')}] {ev}: {desc or '-'}" for ev, desc, ts in events[:12]
        ) or 'SOS created and dispatched.'

        responder_label = 'Awaiting responder acceptance'
        if emergency.assigned_responder:
            responder_label = f"Assigned responder ID #{emergency.assigned_responder_id} (status: {emergency.status})"

        caller_words = (emergency.caller_original_text or emergency.description or '').strip() or '(No verbal description provided)'
        prompt = (
            "You are an emergency dispatch co-pilot in India. Write a concise, strictly neutral, factual 4-bullet "
            "police handoff brief. Rules: NEVER accuse or declare guilt (always use 'reported possible...' for unverified claims); "
            "NEVER invent phone numbers or coordinates; preserve uncertainty.\n"
            f"Incident ID: #{emergency.id} | Trigger: {emergency.trigger_type} | Severity: {emergency.severity}\n"
            f"Coordinates: ({emergency.latitude:.5f}, {emergency.longitude:.5f})\n"
            f"Caller Verbatim Text: {caller_words}\n"
            f"System 1 Suggested Label: {triage.get('category_label', emergency.emergency_type)} "
            f"(Confidence: {triage.get('confidence_pct', int(emergency.triage_confidence * 100))}%)\n"
            f"Hazards Flagged: {', '.join(triage.get('hazards', [])) or 'None specifically identified'}\n"
            f"Responder Status: {responder_label}\n"
            f"Timeline: {timeline_str}"
        )

        brief = cls._call_gemini(prompt)
        if not brief:
            depts = ', '.join(d.replace('_', ' ').title() for d in triage.get('recommended_departments', ['police']))
            helpline_nums = ', '.join(
                h.get('public_helpline', '') for h in triage.get('verified_helplines', []) if h.get('public_helpline')
            ) or '112'
            brief = (
                f"• Incident Assessment (Unverified): {triage.get('neutral_summary') or 'Reported emergency SOS.'}\n"
                f"• Caller Words Preserved: \"{caller_words}\"\n"
                f"• Multi-Department Routing: {depts} | Verified Helplines: {helpline_nums}\n"
                f"• Operational Status: {responder_label}. Human dispatcher oversight active."
            )

        if save_to_emergency:
            try:
                emergency.system2_brief = brief
                emergency.save(update_fields=['system2_brief'])
            except Exception as exc:
                logger.warning(f"[System2] Failed caching brief on Emergency #{emergency.id}: {exc}")

        return brief

    @classmethod
    def analyze_uncertain_alert(cls, emergency):
        """
        Job 2: Dispatcher Co-Pilot guidance when Jev confidence < 65% or Silent SOS.
        """
        triage = getattr(emergency, 'triage_payload', None) or {}
        caller_words = (emergency.caller_original_text or emergency.description or '').strip() or '(Silent 3-sec hold)'
        prompt = (
            "An incoming safety alert has low AI confidence or silent SOS. Give a human control-room dispatcher "
            "3 ultra-concise bullet points: (1) why ambiguity exists, (2) 2 quick yes/no questions to verify victim safety, "
            "(3) recommended backup departments to keep ready. Stay neutral.\n"
            f"Caller Text: {caller_words}\n"
            f"Confidence: {triage.get('confidence_pct', 45)}% | Category: {emergency.emergency_type}"
        )
        guidance = cls._call_gemini(prompt)
        if not guidance:
            guidance = (
                "• Ambiguity Note: Silent hold or sparse panic text; possible high-risk situation cannot be ruled out.\n"
                "• Control-Room Quick Check: Call victim immediately — ask 'Are you in immediate danger?' and 'Can you speak safely?'.\n"
                "• Backup Readiness: Keep Police 112 primary, standby nearest Hospital (108) and Campus/Org Safe Haven."
            )
        return guidance

    @classmethod
    def synthesize_route_safety(cls, route_name, safety_score, lighting, police, reports_count, factors):
        """
        Job 3: Concise 2-line Safe Route synthesis grounded strictly in OSRM & DB hazards.
        """
        factors_txt = '; '.join(factors[:4]) if factors else 'Standard lit public road telemetry.'
        prompt = (
            "Write a calm, factual 1-sentence safety summary (max 28 words) for a commuter comparing walking routes in India. "
            "Use ONLY these facts; never invent streets or crime stats:\n"
            f"Route: {route_name}, Score: {safety_score}/10, Lighting: {lighting}, Police: {police}, "
            f"Nearby Reports: {reports_count}, Signals: {factors_txt}"
        )
        summary = cls._call_gemini(prompt)
        if not summary:
            summary = (
                f"Rated {safety_score}/10 based on {lighting.lower()} visibility, {police.lower()}, "
                f"and {reports_count} community report(s) along this corridor."
            )
        return summary
