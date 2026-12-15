import hashlib
import io
import os
import qrcode
import secrets
import string
from django.db import models
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

class CustomUserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('The Email field must be set')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('role', 'admin') # Automatically make superusers 'admin'

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')

        return self.create_user(email, password, **extra_fields)

class CustomUser(AbstractUser):
    ROLE_ADMIN = 'admin'
    ROLE_SUPERVISOR = 'supervisor'
    ROLE_AMBASSADOR = 'ambassador'
    ROLE_CHOICES = (
        (ROLE_ADMIN, 'Admin'),
        (ROLE_SUPERVISOR, 'Supervisor (view-only)'),
        (ROLE_AMBASSADOR, 'Brand Ambassador'),
    )
    username = None # We will use email as the username
    email = models.EmailField(unique=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='ambassador')
    full_name = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    first_login = models.BooleanField(default=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['full_name']

    objects = CustomUserManager()

    @property
    def is_admin(self):
        """Full admins can create and change records."""
        return self.role == self.ROLE_ADMIN

    @property
    def is_supervisor(self):
        """Supervisors have read-only access to the admin console."""
        return self.role == self.ROLE_SUPERVISOR

    @property
    def can_view_admin_console(self):
        return self.role in (self.ROLE_ADMIN, self.ROLE_SUPERVISOR)

    def __str__(self):
        return self.full_name or self.email

class Organizer(models.Model):
    """External organizer whose own API serves an event's guest roster.

    The app reads ``recipe`` to decide how to talk to that API, so adding an
    organizer is configuration rather than new mobile feature code.
    """

    slug = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=255)
    api_base_url = models.URLField(max_length=500, blank=True)
    recipe = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

class Event(models.Model):
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to='event_logos/', blank=True, null=True)
    flyer = models.ImageField(upload_to='event_flyers/', blank=True, null=True, help_text='Event flyer/poster used for report theming')
    location_text = models.CharField(max_length=255, blank=True, help_text="General location, e.g., 'Lagos, Nigeria'")
    start_date = models.DateField()
    end_date = models.DateField()
    daily_schedule = models.JSONField(default=dict, help_text='e.g., {"2026-11-15": {"start": "08:00", "end": "18:00"}}')
    custom_fields_schema = models.JSONField(default=dict, blank=True, help_text='Extra guest fields, e.g. {"fields": [{"key": "company", "label": "Company", "type": "text"}]}')
    enforce_hours = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    organizer = models.ForeignKey(
        Organizer,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='events',
        help_text='Organizer whose API serves this event. Null only for legacy rows.',
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='created_events')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

class Location(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='locations')
    name = models.CharField(max_length=255)
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    order = models.IntegerField(default=0)

    class Meta:
        ordering = ['order', 'name']

    def __str__(self):
        return f"{self.name} ({self.event.name})"

class GuestCategory(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='categories')
    name = models.CharField(max_length=50)
    color = models.CharField(max_length=7, default='#6B7280', help_text="Hex color code")
    priority = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['-priority', 'name']

    def __str__(self):
        return self.name

class UserEventAccess(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='event_access')
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='user_access')
    assigned_at = models.DateTimeField(auto_now_add=True)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='assignments_made')

    class Meta:
        unique_together = (('user', 'event'),)

    def __str__(self):
        return f"{self.user.full_name or self.user.email} -> {self.event.name}"

# ==========================================
# NEW PHASE 2 MODELS
# ==========================================

def split_guest_name(value):
    """Split a free-text name into a ``(first_name, last_name)`` pair."""
    parts = (value or '').strip().split(None, 1)
    return (parts[0] if parts else '', parts[1] if len(parts) > 1 else '')


class Guest(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='guests')
    category = models.ForeignKey(GuestCategory, on_delete=models.SET_NULL, null=True, blank=True)
    first_name = models.CharField(max_length=255)
    last_name = models.CharField(max_length=255)
    email = models.EmailField(blank=True)
    phone_number = models.CharField(max_length=20, blank=True)
    ticket_number = models.CharField(max_length=32, unique=True, blank=True, editable=False)
    qr_code = models.ImageField(upload_to='qr_codes/', blank=True, null=True)
    custom_data = models.JSONField(default=dict, blank=True) # For Phase 5 custom fields
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def names(self):
        """Full display name, kept so existing clients can read `names`."""
        return f'{self.first_name} {self.last_name}'.strip()

    def __str__(self):
        return self.names

    def clean(self):
        """
        First and last name are the only required guest fields.

        Email and phone number are optional, so the API and dashboard can both
        accept a guest without contact details.
        """
        errors = {}

        if not (self.first_name or '').strip():
            errors['first_name'] = 'A first name is required.'
        if not (self.last_name or '').strip():
            errors['last_name'] = 'A last name is required.'

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        is_new = self.pk is None # Check if this is a brand new object

        # Auto-generate ticket number and QR code if not present
        # 1. Auto-generate ticket number if not present
        if not self.ticket_number:
            # Safeguard: Ensure the event is saved first so it has a real database ID
            if not self.event_id:
                self.event.save()
                
            # Generate base ticket number
            self.ticket_number = f"EVT-{self.event_id}-{secrets.token_hex(4).upper()}"
            
            # FIX 3: Loop to guarantee absolute uniqueness and prevent IntegrityErrors
            while Guest.objects.filter(ticket_number=self.ticket_number).exists():
                self.ticket_number = f"EVT-{self.event_id}-{secrets.token_hex(4).upper()}"
        
        # Save the object to the database first
        super().save(*args, **kwargs)
        
        # 2. Generate QR code only for newly created objects
        if is_new and not self.qr_code:
            qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=10, border=1)
            qr.add_data(self.ticket_number)
            qr.make(fit=True)
            img = qr.make_image(fill='black', back_color='white')
            
            # Ensure directory exists
            qr_dir = os.path.join(settings.MEDIA_ROOT, 'qr_codes')
            os.makedirs(qr_dir, exist_ok=True)
            
            # FIX 4: Use Django's ContentFile. This is much safer than raw file paths 
            # because it works perfectly even if you later switch to cloud storage (like AWS S3).
            buffer = io.BytesIO()
            img.save(buffer, format='PNG')
            buffer.seek(0)
            
            filename = f"{self.ticket_number}.png"
            self.qr_code.save(filename, ContentFile(buffer.getvalue()), save=False)
            # Save the updated qr_code path to the database
            super().save(update_fields=['qr_code'])

    class Meta:
        indexes = [
            models.Index(fields=['event', 'ticket_number']),
            models.Index(fields=['event', 'first_name', 'last_name']),
            models.Index(fields=['email']),
        ]

class Accreditation(models.Model):
    guest = models.ForeignKey(Guest, on_delete=models.CASCADE, related_name='accreditations')
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='accreditations')
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='verifications')
    location = models.ForeignKey(Location, on_delete=models.SET_NULL, null=True)
    date = models.DateField(auto_now_add=True)
    time = models.TimeField(auto_now_add=True)
    is_accredited = models.BooleanField(default=True)

    class Meta:
        # CRITICAL: Prevents double check-in for the same guest on the same date
        unique_together = (('guest', 'date'),)
        ordering = ['-date', '-time']
        indexes = [
            models.Index(fields=['event', 'date']),
            models.Index(fields=['verified_by', 'date']),
        ]

    def __str__(self):
        return f"{self.guest.names} - {self.date}"

class OrganizerAccreditation(models.Model):
    """Accreditation performed through an organizer's API, mirrored for reports.

    This is deliberately separate from ``Accreditation``: organizer guests live
    in the organizer's system and may be accredited once for a lifetime, so
    they do not fit the backend guest table's daily-unique rule.
    """

    SOURCE_SCAN = 'scan'
    SOURCE_MANUAL = 'manual'
    SOURCE_CHOICES = (
        (SOURCE_SCAN, 'Scan'),
        (SOURCE_MANUAL, 'Manual'),
    )

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='organizer_accreditations')
    guest_external_id = models.CharField(max_length=64)
    guest_name = models.CharField(max_length=255, blank=True)
    code = models.CharField(max_length=255, blank=True)
    accredited_at = models.DateTimeField()
    source = models.CharField(max_length=16, choices=SOURCE_CHOICES, default=SOURCE_SCAN)
    idempotency_key = models.CharField(max_length=255)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='organizer_accreditations',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = (('event', 'guest_external_id', 'idempotency_key'),)
        ordering = ['-accredited_at']
        indexes = [
            models.Index(fields=['event', 'accredited_at'], name='org_accred_event_time_idx'),
        ]

    def __str__(self):
        return f"{self.guest_name or self.guest_external_id} - {self.event.name}"

def generate_api_key():
    return secrets.token_urlsafe(32)


def hash_api_key(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class OrganizerAPIKey(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='api_keys')
    organizer_name = models.CharField(max_length=255)
    # Only the SHA-256 digest of the key is ever stored; the raw value is
    # shown once at creation time and sent to the organizer by the admin.
    key_hash = models.CharField(max_length=64, unique=True)
    key_prefix = models.CharField(max_length=12)  # first bytes, for identification only
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='organizer_api_keys'
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.organizer_name} - {self.event.name}"

class AuditLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=100) # e.g., "check_in", "api_guest_create"
    resource_type = models.CharField(max_length=50) # e.g., "Guest", "Accreditation"
    resource_id = models.IntegerField(null=True, blank=True)
    details = models.JSONField(default=dict)
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.action} - {self.timestamp}"