from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from .models import Emergency
from .serializers import EmergencySerializer, CreateEmergencySerializer
from .services import EmergencyService


class CreateEmergencyAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = CreateEmergencySerializer(data=request.data)
        if serializer.is_valid():
            emergency = EmergencyService.create_emergency(
                user=request.user,
                latitude=serializer.validated_data['latitude'],
                longitude=serializer.validated_data['longitude'],
                trigger_type=serializer.validated_data.get('trigger_type', 'button'),
                description=serializer.validated_data.get('description', ''),
            )
            triage = emergency.triage_payload or {}
            return Response({
                'success': True,
                'emergency_id': emergency.id,
                'track_url': f'/emergency/{emergency.id}/track/',
                'triage': triage,
                'verified_helplines': triage.get('verified_helplines', []),
                'emergency': EmergencySerializer(emergency).data,
                'message': 'SOS activated across Local Resident, Organization, and Official response networks!',
            }, status=status.HTTP_201_CREATED)
        return Response({'success': False, 'errors': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)


class EmergencyStatusAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        emergencies = Emergency.objects.filter(victim=request.user).order_by('-created_at')[:5]
        return Response({'emergencies': EmergencySerializer(emergencies, many=True).data})


class EmergencyDetailAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        emergency = get_object_or_404(Emergency, pk=pk)
        if emergency.victim != request.user and request.user not in emergency.notified_contacts.all():
            if not (request.user.is_staff or request.user.is_local_resident() or request.user.role == 'organization'):
                return Response({'success': False, 'error': 'Access denied.'}, status=status.HTTP_403_FORBIDDEN)
        return Response({
            'success': True,
            'emergency': EmergencySerializer(emergency).data,
            'triage': emergency.triage_payload or {},
            'system2_brief': emergency.system2_brief or '',
        })


class AcceptEmergencyAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not getattr(request.user, 'can_act_as_helper', False):
            return Response(
                {'success': False, 'message': 'Only verified community helpers can accept SOS dispatches.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        try:
            emergency = Emergency.objects.get(pk=pk, status='ACTIVE')
            EmergencyService.accept_emergency(emergency, request.user)
            return Response({
                'success': True,
                'track_url': f'/emergency/{emergency.id}/track/',
                'message': 'Emergency accepted by responder',
            })
        except Emergency.DoesNotExist:
            return Response({'success': False, 'message': 'Active emergency not found'}, status=404)


class ResidentChoiceAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not getattr(request.user, 'can_act_as_helper', False):
            return Response(
                {'success': False, 'message': 'Only verified community helpers can respond to SOS dispatches.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        emergency = get_object_or_404(Emergency, pk=pk)
        choice = str(request.data.get('choice', 'witness_safe')).strip()
        reason = str(request.data.get('declined_reason', '')).strip()
        valid_choices = {'witness_safe', 'safe_haven_door', 'first_aid', 'safe_escort', 'decline_unsafe'}
        if choice not in valid_choices:
            choice = 'witness_safe'

        resp = EmergencyService.record_resident_choice(emergency, request.user, choice=choice, reason=reason)
        if not resp:
            return Response({'success': False, 'message': 'Resident profile required.'}, status=status.HTTP_400_BAD_REQUEST)
        return Response({
            'success': True,
            'choice': resp.responder_choice,
            'choice_display': resp.get_responder_choice_display(),
            'track_url': f'/emergency/{emergency.id}/track/',
        })


class CloseEmergencyAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        try:
            emergency = Emergency.objects.get(pk=pk, victim=request.user)
            EmergencyService.close_emergency(emergency)
            return Response({'success': True, 'message': 'Emergency closed'})
        except Emergency.DoesNotExist:
            return Response({'success': False, 'message': 'Emergency not found'}, status=404)
