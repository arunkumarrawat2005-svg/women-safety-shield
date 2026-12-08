from django.db import models
from django.utils import timezone


class GovAlert(models.Model):
    CHANNEL_CHOICES = [
        ('112_ERSS', '112 National Emergency (ERSS)'),
        ('police_112', 'Police Department (112)'),
        ('fire_101', 'Fire & Rescue Services (101 / 1906)'),
        ('ambulance_108', 'Ambulance & Medical Services (108 / 102)'),
        ('women_181', 'Women Support Services (181 / 1090 / 1091)'),
        ('child_1098', 'Child Protection Services (1098)'),
        ('traffic_1073', 'Traffic Police / Road Safety (1073 / 112)'),
        ('disaster_1077', 'Disaster Management / District Control (1070 / 1077)'),
        ('railway_139', 'Railway Emergency / RPF / GRP (139)'),
        ('twilio_sms', 'Police Control Room SMS'),
        ('twilio_call', 'Police Control Room Automated Call'),
    ]
    STATUS_CHOICES = [
        ('DISPATCHED', 'Dispatched'),
        ('DELIVERED', 'Delivered'),
        ('ACKNOWLEDGED', 'Acknowledged by Control Room'),
        ('STANDBY', 'Standby (Logged / Non-Critical Escort)'),
        ('FAILED', 'Failed'),
    ]

    sos_event = models.ForeignKey('emergency.Emergency', on_delete=models.CASCADE, related_name='gov_alerts')
    channel = models.CharField(max_length=50, choices=CHANNEL_CHOICES, default='112_ERSS')
    lead_department = models.CharField(max_length=40, default='police', blank=True)
    recommended_helplines = models.JSONField(default=list, blank=True)
    sent_at = models.DateTimeField(auto_now_add=True)
    delivery_status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='DISPATCHED')
    response_payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-sent_at']

    def __str__(self):
        return f"Gov Alert #{self.id} for SOS #{self.sos_event_id} ({self.channel}) - {self.delivery_status}"


class HelplineRegistry(models.Model):
    """
    Verified official contact registry per state/district and service type.
    Enforces PDF rule: Never let any language model invent emergency helpline numbers.
    """
    DEPARTMENT_CHOICES = [
        ('police', 'Police Department'),
        ('fire_rescue', 'Fire & Rescue Services'),
        ('ambulance_medical', 'Ambulance & Medical Services'),
        ('women_support', 'Women Safety / Support Services'),
        ('child_protection', 'Child Protection Services'),
        ('traffic_police', 'Traffic Police / Road Safety'),
        ('disaster_management', 'Disaster Management / District Control'),
        ('railway_police', 'Railway Emergency / Railway Police'),
    ]

    service_id = models.CharField(max_length=64, unique=True)
    state = models.CharField(max_length=80, default='India (National)', db_index=True)
    district = models.CharField(max_length=100, default='All Districts', db_index=True)
    department_key = models.CharField(max_length=40, choices=DEPARTMENT_CHOICES, db_index=True)
    official_name = models.CharField(max_length=160)
    public_helpline = models.CharField(max_length=32)
    coverage_area = models.CharField(max_length=160, default='Pan-India / State')
    operating_hours = models.CharField(max_length=80, default='24/7')
    source_url = models.URLField(blank=True)
    last_verified_date = models.DateField(default=timezone.localdate)
    next_review_date = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ['state', 'department_key', 'public_helpline']

    def __str__(self):
        return f"{self.public_helpline} - {self.official_name} ({self.state} / {self.district})"
