from unittest.mock import patch, MagicMock
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

from community.models import TrustedContact
from emergency.models import Emergency
from emergency.services import EmergencyService
from emergency.system2 import SystemTwoCoPilot
from emergency.triage import JevSystemOneTriage, PHYSICAL_CATEGORY_DEFINITIONS
from gov_alerts.models import GovAlert, HelplineRegistry
from gov_alerts.registry import lookup_verified_helplines
from local_residents.models import LocalResident, LocalResidentResponse
from organization.models import Organization

User = get_user_model()


class DualProcessTriageTests(TestCase):
    def setUp(self):
        self.victim = User.objects.create_user(
            username='triage_victim',
            email='victim_triage@test.com',
            password='Password123!',
            first_name='Priya',
            last_name='Verma',
            phone='+919800011122',
            role='user',
        )
        self.resident_user = User.objects.create_user(
            username='triage_resident',
            email='res_triage@test.com',
            password='Password123!',
            first_name='Kavita',
            last_name='Rao',
            phone='+919800033344',
            role='local_resident',
            is_verified=True,
        )
        self.resident = LocalResident.objects.create(
            user=self.resident_user,
            local_resident_type='volunteer',
            skills='First Aid, Safe Haven Room',
            is_verified=True,
            is_available=True,
            latitude=28.4744,
            longitude=77.5039,
        )
        self.org_user = User.objects.create_user(
            username='hospital_user',
            email='hosp@test.com',
            password='Password123!',
            role='organization',
            is_verified=True,
        )
        self.hospital = Organization.objects.create(
            user=self.org_user,
            name='Sharda Trauma Center',
            org_type='hospital',
            address='Knowledge Park III, Greater Noida',
            contact_email='er@sharda.test',
            contact_phone='+911202329999',
            is_verified=True,
            latitude=28.4730,
            longitude=77.4820,
        )
        self.admin_user = User.objects.create_superuser(
            username='triage_admin',
            email='admin@wss.test',
            password='Password123!',
        )

    def test_10_physical_categories_and_no_cybercrime(self):
        self.assertEqual(len(PHYSICAL_CATEGORY_DEFINITIONS), 10)
        self.assertNotIn('cybercrime', PHYSICAL_CATEGORY_DEFINITIONS)

        cases = [
            ('Man with knife attacking me near gate', 'active_violence_assault', 'police', 'HIGH_RISK_ATTACK'),
            ('LPG gas cylinder leak and heavy smoke in building', 'fire_gas_collapse', 'fire_rescue', 'SCENE_HAZARD'),
            ('Car hit pedestrian bleeding on highway traffic crash', 'road_accident', 'traffic_police', 'CAUTION_ROAD'),
            ('Friend fainted chest pain suspected heart attack need ambulance', 'medical_emergency', 'ambulance_medical', 'SAFE_AID'),
            ('Husband beating me and locked me inside home dowry threat', 'domestic_violence', 'police', 'CAUTIOUS_DOMESTIC'),
            ('Koi peecha kar raha hai near metro station following me', 'stalking_harassment', 'police', 'CAUTION_STALKING'),
            ('Flash flood trapped residents earthquake collapse', 'disaster_mass_hazard', 'disaster_management', 'SCENE_HAZARD'),
            ('Person fell on railway track at train station', 'railway_emergency', 'railway_police', 'SCENE_HAZARD'),
            ('Stranded alone late night no auto battery low need escort', 'stranded_escort', 'women_support', 'SAFE_ESCORT'),
            ('', 'uncertain_general', 'police', 'CAUTION_UNKNOWN'),
        ]
        for text, exp_cat, exp_lead, exp_tier in cases:
            res = JevSystemOneTriage.classify(
                description=text,
                trigger_type='voice' if text else 'button',
                latitude=28.4744,
                longitude=77.5039,
            )
            self.assertEqual(res['emergency_type'], exp_cat, f"Failed for '{text}'")
            self.assertEqual(res['lead_department'], exp_lead)
            self.assertEqual(res['resident_risk_tier'], exp_tier)

    def test_verified_up_district_helpline_lookup(self):
        helplines = lookup_verified_helplines(28.4744, 77.5039, ['women_support', 'disaster_management'])
        numbers = {h['public_helpline'] for h in helplines}
        self.assertIn('112', numbers)
        self.assertIn('1090', numbers)
        self.assertIn('1077', numbers)
        self.assertTrue(HelplineRegistry.objects.filter(service_id='IN-UP-1090').exists())

    @patch('emergency.triage.requests.post')
    def test_jev_api_integration_path(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            'incident_category': {'choice': 'road_accident', 'confidence': 0.91},
            'severity': {'score': '3'},
            'needs_police': {'noul': 0.88},
            'needs_ambulance': {'noul': 0.96},
            'needs_fire_rescue': {'noul': 0.82},
            'needs_traffic_police': {'noul': 0.95},
            'has_attack_or_weapon_risk': {'noul': 0.05},
            'has_physical_scene_hazard': {'noul': 0.85},
            'is_indoor_domestic': {'noul': 0.01},
        }
        mock_post.return_value = mock_resp

        with self.settings(TYPESAFE_API_KEY='test-jev-key'):
            res = JevSystemOneTriage.classify(
                description='Car hit a pedestrian near gate 1',
                trigger_type='voice',
                latitude=28.4744,
                longitude=77.5039,
            )
        self.assertEqual(res['engine'], 'jev_system1')
        self.assertEqual(res['emergency_type'], 'road_accident')
        self.assertEqual(res['confidence'], 0.91)
        self.assertFalse(res['human_review_required'])
        self.assertIn('fire_rescue', res['recommended_departments'])
        self.assertIn('ambulance_medical', res['recommended_departments'])

    def test_domestic_sos_excludes_spouse_and_sets_cautious_banner(self):
        spouse_user = User.objects.create_user(
            username='spouse_user', email='spouse@test.com', password='Password123!', phone='9911001100'
        )
        friend_user = User.objects.create_user(
            username='friend_user', email='friend@test.com', password='Password123!', phone='9911001101'
        )
        TrustedContact.objects.create(user=self.victim, contact=spouse_user, name='Spouse', relation='spouse', is_active=True)
        TrustedContact.objects.create(user=self.victim, contact=friend_user, name='Sister', relation='sibling', is_active=True)

        em = EmergencyService.create_emergency(
            user=self.victim,
            latitude=28.4744,
            longitude=77.5039,
            trigger_type='voice',
            description='Husband is abusing and locked me in the room',
        )
        self.assertEqual(em.emergency_type, 'domestic_violence')
        self.assertNotIn(spouse_user, em.notified_contacts.all())
        self.assertIn(friend_user, em.notified_contacts.all())

        lr = LocalResidentResponse.objects.get(sos_event=em, resident=self.resident)
        self.assertEqual(lr.disclosed_hazard_tier, 'CAUTIOUS_DOMESTIC')
        self.assertIn('Do NOT enter private residence', lr.safe_goal_text)
        self.assertTrue(GovAlert.objects.filter(sos_event=em, channel='112_ERSS').exists())

    def test_silent_sos_flags_human_review_and_resident_informed_choice(self):
        em = EmergencyService.create_emergency(
            user=self.victim,
            latitude=28.4744,
            longitude=77.5039,
            trigger_type='button',
            description='',
        )
        self.assertEqual(em.emergency_type, 'uncertain_general')
        self.assertTrue(em.human_review_required)
        self.assertTrue(bool(em.system2_brief))

        # Local resident logs in and chooses to decline safely via view
        self.client.force_login(self.resident_user)
        resp = self.client.post(
            reverse('resident_respond_choice', args=[em.id]),
            {'choice': 'decline_unsafe', 'declined_reason': 'Outside radius / unsafe alley'},
        )
        self.assertEqual(resp.status_code, 302)
        lr = LocalResidentResponse.objects.get(sos_event=em, resident=self.resident)
        self.assertEqual(lr.status, 'declined')
        self.assertEqual(lr.responder_choice, 'decline_unsafe')

    def test_system2_safe_route_synthesis_and_views_render(self):
        em = EmergencyService.create_emergency(
            user=self.victim,
            latitude=28.4744,
            longitude=77.5039,
            trigger_type='voice',
            description='Someone is stalking me near metro station',
        )
        brief = SystemTwoCoPilot.generate_police_handoff_brief(em)
        self.assertIn('Reported possible', brief)

        route_note = SystemTwoCoPilot.synthesize_route_safety(
            'Main Road', 8.9, 'High', 'PCR Beat', 0, ['Commercial lit road']
        )
        self.assertIn('8.9/10', route_note)

        # Render home, track, police handoff, admin dashboard
        self.client.force_login(self.admin_user)
        for url in [
            reverse('home'),
            reverse('emergency_track', args=[em.id]),
            reverse('police_handoff', args=[em.id]),
            reverse('admin_dashboard'),
        ]:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, f"GET {url} failed with {r.status_code}")

    def test_rest_api_sos_parity_and_resident_choice(self):
        self.client.force_login(self.victim)
        res = self.client.post(
            '/api/emergency/create/',
            {
                'latitude': 28.4744,
                'longitude': 77.5039,
                'trigger_type': 'shake',
                'description': 'Chest pain and dizziness near hostel gate',
            },
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 201)
        data = res.json()
        self.assertTrue(data.get('success'))
        self.assertIn('emergency_id', data)
        self.assertIn('track_url', data)
        self.assertEqual(data['triage']['emergency_type'], 'medical_emergency')
        self.assertEqual(data['triage']['lead_department'], 'ambulance_medical')

        em_id = data['emergency_id']
        detail = self.client.get(f'/api/emergency/{em_id}/')
        self.assertEqual(detail.status_code, 200)
        self.assertTrue(detail.json().get('system2_brief'))

        # Resident uses matching REST API endpoint for Informed Choice
        self.client.force_login(self.resident_user)
        choice_res = self.client.post(
            f'/api/emergency/{em_id}/resident-choice/',
            {'choice': 'first_aid'},
            content_type='application/json',
        )
        self.assertEqual(choice_res.status_code, 200)
        self.assertEqual(choice_res.json().get('choice'), 'first_aid')

    def test_download_apk_endpoint(self):
        res = self.client.get(reverse('download_apk'))
        self.assertEqual(res.status_code, 200)
        self.assertIn('safety-shield.apk', res.headers.get('Content-Disposition', ''))
        if hasattr(res, 'close'):
            res.close()
