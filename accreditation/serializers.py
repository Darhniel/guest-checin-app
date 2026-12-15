import base64
import binascii
from django.db import transaction
from django.views import generic
from django.core.files.base import ContentFile
from rest_framework import serializers
from django.contrib.auth import get_user_model
from .recipe_validation import default_database_for_slug, validate_recipe
from .models import (
    Accreditation,
    Event,
    Guest,
    Location,
    GuestCategory,
    Organizer,
    OrganizerAccreditation,
    OrganizerAPIKey,
    UserEventAccess,
    split_guest_name,
)

User = get_user_model()

# Event flyers are sent from the dashboard as base64 data URLs inside the JSON
# event payload. Keep the same 5 MB ceiling the upload UI advertises.
FLYER_MAX_BYTES = 5 * 1024 * 1024
FLYER_MIME_EXTENSIONS = {
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/webp': '.webp',
    'image/gif': '.gif',
}


class Base64ImageField(serializers.ImageField):
    """ImageField that also accepts a ``data:<mime>;base64,<payload>`` string.

    The dashboard keeps the whole event (including nested locations and
    categories) in one JSON request, so the flyer cannot be a multipart part.
    Decoding the data URL here keeps that single-request flow while still
    storing a real image file on the model.
    """

    def to_internal_value(self, data):
        if isinstance(data, str) and data.startswith('data:'):
            try:
                header, payload = data.split(',', 1)
                metadata = header[5:]
            except ValueError:
                raise serializers.ValidationError('Invalid flyer data.')

            mime_type = metadata.split(';', 1)[0].strip().lower()
            if ';base64' not in metadata.lower():
                raise serializers.ValidationError(
                    'Flyer must be base64-encoded.'
                )
            if mime_type not in FLYER_MIME_EXTENSIONS:
                raise serializers.ValidationError(
                    'Upload a PNG, JPG, WebP, or GIF image.'
                )

            try:
                decoded = base64.b64decode(payload, validate=True)
            except (binascii.Error, ValueError):
                raise serializers.ValidationError('Invalid flyer data.')

            if len(decoded) > FLYER_MAX_BYTES:
                raise serializers.ValidationError(
                    'Flyer must be 5 MB or smaller.'
                )

            data = ContentFile(
                decoded,
                name=f'flyer{FLYER_MIME_EXTENSIONS[mime_type]}',
            )

        return super().to_internal_value(data)

class ActiveListSerializer(serializers.ListSerializer):
    """Only expose active rows while still supporting nested writes."""

    def to_representation(self, data):
        iterable = data.all() if hasattr(data, 'all') else data
        return super().to_representation(
            [item for item in iterable if getattr(item, 'is_active', True)]
        )

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'email', 'full_name', 'phone', 'role', 'first_login', 'is_active', 'date_joined')
        read_only_fields = ('id', 'first_login', 'date_joined')

class UserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=True, style={'input_type': 'password'})
    full_name = serializers.CharField(required=True)
    email = serializers.EmailField(required=True)

    class Meta:
        model = User
        fields = ('email', 'full_name', 'phone', 'password', 'role')

    def create(self, validated_data):
        user = User.objects.create_user(
            email=validated_data['email'],
            full_name=validated_data['full_name'],
            phone=validated_data.get('phone', ''),
            password=validated_data['password'],
            role=validated_data.get('role', 'ambassador'),
            first_login=True
        )
        return user

class AdminCreateSerializer(serializers.ModelSerializer):
    """Create an admin or a view-only supervisor.

    The role is intentionally limited so this endpoint can never be used to
    mint ambassadors (or anything else) by accident.
    """

    password = serializers.CharField(write_only=True, required=True, style={'input_type': 'password'})
    full_name = serializers.CharField(required=True)
    email = serializers.EmailField(required=True)
    role = serializers.ChoiceField(
        choices=(User.ROLE_ADMIN, User.ROLE_SUPERVISOR),
        default=User.ROLE_SUPERVISOR,
    )

    class Meta:
        model = User
        fields = ('email', 'full_name', 'phone', 'password', 'role')

    def create(self, validated_data):
        return User.objects.create_user(
            email=validated_data['email'],
            full_name=validated_data['full_name'],
            phone=validated_data.get('phone', ''),
            password=validated_data['password'],
            role=validated_data.get('role', User.ROLE_SUPERVISOR),
            first_login=True,
        )

class LocationSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = Location
        fields = ('id', 'name', 'description', 'is_active', 'order')
        list_serializer_class = ActiveListSerializer

class GuestCategorySerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = GuestCategory
        fields = ('id', 'name', 'color', 'priority', 'is_active')
        read_only_fields = ('is_active',)
        list_serializer_class = ActiveListSerializer

class OrganizerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organizer
        fields = ('id', 'slug', 'name', 'api_base_url', 'is_active')
        read_only_fields = fields

class OrganizerDetailSerializer(serializers.ModelSerializer):
    """Full organizer, including the recipe, for the console editor."""

    event_count = serializers.SerializerMethodField()
    auth_redacted = serializers.SerializerMethodField()

    class Meta:
        model = Organizer
        fields = (
            'id', 'slug', 'name', 'api_base_url', 'recipe', 'is_active',
            'event_count', 'auth_redacted', 'created_at', 'updated_at',
        )
        read_only_fields = fields

    def get_event_count(self, obj):
        return obj.events.count()

    def _should_redact_auth(self, instance, request):
        user = getattr(request, 'user', None)
        if user is None or getattr(user, 'role', None) == 'admin':
            return False
        api = (instance.recipe or {}).get('api')
        auth = api.get('auth') if isinstance(api, dict) else None
        return isinstance(auth, dict) and auth.get('type') not in (None, 'none')

    def get_auth_redacted(self, obj):
        return self._should_redact_auth(obj, self.context.get('request'))

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Recipe auth secrets are for delivery to the app via the per-event
        # recipe endpoint, not for read-only console roles.
        if self._should_redact_auth(instance, self.context.get('request')):
            recipe = dict(data.get('recipe') or {})
            api = dict(recipe.get('api') or {})
            api.pop('auth', None)
            recipe['api'] = api
            data['recipe'] = recipe
        return data


class OrganizerWriteSerializer(serializers.ModelSerializer):
    """Create or edit an organizer from the dashboard.

    The recipe's identity fields are filled from the row before validation, so
    the form only has to describe behaviour. ``_organizer_recipe_payload`` does
    the same when the app reads the recipe, which keeps the stored JSON and the
    served recipe in step.
    """

    api_base_url = serializers.URLField(max_length=500, required=True)

    class Meta:
        model = Organizer
        fields = ('id', 'slug', 'name', 'api_base_url', 'recipe', 'is_active')

    def validate_recipe(self, value):
        if not value:
            raise serializers.ValidationError(
                'A recipe is required so the app knows how to talk to this organizer.'
            )
        if not isinstance(value, dict):
            raise serializers.ValidationError('The recipe must be a JSON object.')
        return value

    def validate(self, attrs):
        instance = self.instance
        recipe = dict(
            attrs.get('recipe')
            or (instance.recipe if instance is not None else {})
            or {}
        )
        slug = attrs.get('slug', getattr(instance, 'slug', '') or '')
        name = attrs.get('name', getattr(instance, 'name', '') or '')
        api_base_url = attrs.get(
            'api_base_url', getattr(instance, 'api_base_url', '') or ''
        )

        # The slug is how the app addresses an organizer, and devices keep their
        # queue under it. Renaming a bound organizer would strand those events,
        # so refuse until they are moved to another organizer.
        if instance is not None and slug != (instance.slug or ''):
            event_count = instance.events.count()
            if event_count:
                raise serializers.ValidationError(
                    {
                        'slug': (
                            f'{event_count} '
                            f'{"event" if event_count == 1 else "events"} '
                            f'{"is" if event_count == 1 else "are"} bound to '
                            f'{instance.slug!r}. Move them to another organizer '
                            'before changing the slug.'
                        )
                    }
                )

        recipe.setdefault('schema_version', 1)
        recipe['organizer'] = {'slug': slug, 'name': name}
        recipe['database'] = recipe.get('database') or default_database_for_slug(slug)
        recipe['api'] = {**(recipe.get('api') or {}), 'base_url': api_base_url}

        errors = validate_recipe(recipe)
        if errors:
            raise serializers.ValidationError({'recipe': errors})

        # Two organizers sharing one local database file would mix their rosters
        # and queues on the device, so refuse the clash here.
        filename = (recipe.get('database') or {}).get('filename')
        others = Organizer.objects.exclude(pk=getattr(instance, 'pk', None))
        for other in others:
            other_database = (other.recipe or {}).get('database') or {}
            other_filename = other_database.get('filename') or default_database_for_slug(other.slug)['filename']
            if filename and other_filename == filename:
                raise serializers.ValidationError(
                    {
                        'recipe': [
                            'database.filename: '
                            f'{filename} is already used by {other.name}. '
                            'Each organizer needs its own local database file.'
                        ]
                    }
                )

        attrs['recipe'] = recipe
        return attrs


class EventSerializer(serializers.ModelSerializer):
    locations = LocationSerializer(many=True, required=False)
    categories = GuestCategorySerializer(many=True, required=False)
    created_by = UserSerializer(read_only=True)
    ambassadors = serializers.SerializerMethodField()
    flyer = Base64ImageField(required=False, allow_null=True)
    organizer = OrganizerSerializer(read_only=True)
    organizer_id = serializers.PrimaryKeyRelatedField(
        queryset=Organizer.objects.all(),
        source='organizer',
        write_only=True,
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Event
        fields = (
            'id', 'name', 'description', 'logo', 'flyer', 'location_text', 
            'start_date', 'end_date', 'daily_schedule', 'custom_fields_schema',
            'enforce_hours', 'is_active', 'organizer', 'organizer_id',
            'created_by', 'created_at', 'locations', 'categories', 'ambassadors'
        )

    def get_ambassadors(self, obj):
        # Fetch all access records for this event and grab the associated user
        # ⚠️ IMPORTANT: If your ForeignKey in UserEventAccess is named 'ambassador' 
        # instead of 'user', change 'access.user' to 'access.ambassador' below.
        accesses = UserEventAccess.objects.filter(event=obj).select_related('user')
        
        # Serialize and return the list of users
        return UserSerializer([access.user for access in accesses], many=True).data

    def validate(self, attrs):
        """An event must belong to an organizer.

        The model column stays nullable so pre-backfill rows can still be
        loaded, but no new event and no edit may leave the binding empty.
        """
        if 'organizer' in attrs:
            if attrs['organizer'] is None:
                raise serializers.ValidationError(
                    {'organizer_id': 'Choose an organizer for this event.'}
                )
        elif self.instance is None or self.instance.organizer_id is None:
            raise serializers.ValidationError(
                {'organizer_id': 'Choose an organizer for this event.'}
            )
        return attrs

    @staticmethod
    def _sync_locations(event, locations_data):
        existing = {location.id: location for location in event.locations.all()}
        kept_ids = []

        for index, location_data in enumerate(locations_data):
            data = dict(location_data)
            location_id = data.pop('id', None)
            data.pop('is_active', None)
            data['order'] = data.get('order', index)

            location = existing.get(location_id) if location_id else None
            if location is None:
                location = Location.objects.create(event=event, **data)
            else:
                for attribute, value in data.items():
                    setattr(location, attribute, value)
                location.is_active = True
                location.save()

            kept_ids.append(location.id)

        # Keep historical references intact but hide removed points from the UI.
        event.locations.exclude(id__in=kept_ids).update(is_active=False)

    @staticmethod
    def _sync_categories(event, categories_data):
        existing = {category.id: category for category in event.categories.all()}
        kept_ids = []

        for category_data in categories_data:
            data = dict(category_data)
            category_id = data.pop('id', None)
            data.pop('is_active', None)

            category = existing.get(category_id) if category_id else None
            if category is None:
                category = GuestCategory.objects.create(event=event, **data)
            else:
                for attribute, value in data.items():
                    setattr(category, attribute, value)
                category.is_active = True
                category.save()

            kept_ids.append(category.id)

        # Past guests keep their category, but it is no longer offered for new guests.
        event.categories.exclude(id__in=kept_ids).update(is_active=False)

    @transaction.atomic
    def create(self, validated_data):
        locations_data = validated_data.pop('locations', [])
        categories_data = validated_data.pop('categories', [])
        event = Event.objects.create(**validated_data)

        self._sync_locations(event, locations_data)
        self._sync_categories(event, categories_data)
        return event

    @transaction.atomic
    def update(self, instance, validated_data):
        locations_data = validated_data.pop('locations', None)
        categories_data = validated_data.pop('categories', None)

        for attribute, value in validated_data.items():
            setattr(instance, attribute, value)
        instance.save()

        if locations_data is not None:
            self._sync_locations(instance, locations_data)
        if categories_data is not None:
            self._sync_categories(instance, categories_data)

        return instance

# 🛡️ PRIVACY RULE: Ambassadors only see this
class GuestSummarySerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)
    category_color = serializers.CharField(source='category.color', read_only=True)
    is_checked_in_today = serializers.SerializerMethodField()
    # Full name is derived from first_name/last_name but still emitted as
    # `names` so installed mobile clients and the dashboard keep working.
    names = serializers.CharField(read_only=True)
    adult_names = serializers.CharField(source='names', read_only=True)

    class Meta:
        model = Guest
        fields = ('id', 'names', 'first_name', 'last_name', 'adult_names', 'category_name', 'category_color', 'is_checked_in_today', 'ticket_number')

    def get_is_checked_in_today(self, obj):
        from django.utils import timezone
        today = timezone.localdate()
        return obj.accreditations.filter(date=today, is_accredited=True).exists()

# 🛡️ PRIVACY RULE: Admins see this
class GuestDetailSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)
    is_checked_in_today = serializers.SerializerMethodField()
    names = serializers.CharField(read_only=True)
    adult_names = serializers.CharField(source='names', read_only=True)
    # `phone` is kept as a read-only alias for clients built before the
    # phone_number rename.
    phone = serializers.CharField(source='phone_number', read_only=True)

    class Meta:
        model = Guest
        fields = ('id', 'names', 'first_name', 'last_name', 'adult_names', 'email', 'phone', 'phone_number', 'category_name', 'ticket_number', 'custom_data', 'is_checked_in_today')

    def get_is_checked_in_today(self, obj):
        from django.utils import timezone
        today = timezone.localdate()
        return obj.accreditations.filter(date=today, is_accredited=True).exists()

class AccreditationSerializer(serializers.ModelSerializer):
    guest_name = serializers.CharField(source='guest.names', read_only=True)
    category_name = serializers.CharField(source='guest.category.name', read_only=True)
    verified_by_name = serializers.CharField(source='verified_by.full_name', read_only=True, allow_null=True)
    location_name = serializers.CharField(source='location.name', read_only=True, allow_null=True)

    class Meta:
        model = Accreditation
        fields = ('id', 'guest_name', 'category_name', 'verified_by_name', 'location_name', 'date', 'time', 'is_accredited')

class OrganizerAccreditationSerializer(serializers.ModelSerializer):
    """Inbound mirror of an accreditation already written to the organizer API."""

    class Meta:
        model = OrganizerAccreditation
        fields = (
            'id', 'guest_external_id', 'guest_name', 'code', 'accredited_at',
            'source', 'idempotency_key', 'created_at',
        )
        read_only_fields = ('id', 'created_at')

class OrganizerAPIKeySerializer(serializers.ModelSerializer):
    """Masked representation — the raw key is never returned here."""

    class Meta:
        model = OrganizerAPIKey
        fields = ('id', 'organizer_name', 'key_prefix', 'is_active', 'created_at', 'last_used')
        read_only_fields = fields

class OrganizerAPIKeyCreateSerializer(serializers.Serializer):
    organizer_name = serializers.CharField(max_length=255, trim_whitespace=True)

    def validate_organizer_name(self, value):
        if not value.strip():
            raise serializers.ValidationError('Organizer name is required.')
        return value

class OrganizerGuestSerializer(serializers.Serializer):
    """
    One guest row accepted by the bulk-ingest endpoints.

    `first_name` and `last_name` are required; email and phone are optional.
    `names` / `adult_names` remain accepted as deprecated single-field aliases
    for older organizer sheets and are split into a first and last name.
    """
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    names = serializers.CharField(required=False, allow_blank=True, write_only=True)
    adult_names = serializers.CharField(required=False, allow_blank=True, write_only=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=20)
    phone_number = serializers.CharField(required=False, allow_blank=True, max_length=20)
    category_name = serializers.CharField(required=False, allow_blank=True)
    custom_data = serializers.DictField(required=False, default=dict)

    def validate(self, attrs):
        first_name = (attrs.get('first_name') or '').strip()
        last_name = (attrs.get('last_name') or '').strip()
        legacy_name = (attrs.get('names') or attrs.get('adult_names') or '').strip()

        if not first_name and not last_name and legacy_name:
            first_name, last_name = split_guest_name(legacy_name)

        errors = {}
        if not first_name:
            errors['first_name'] = 'A first name is required.'
        # A legacy single-field name may be a mononym such as "Prince"; new
        # payloads must send both name columns.
        if not last_name and not legacy_name:
            errors['last_name'] = 'A last name is required.'
        if errors:
            raise serializers.ValidationError(errors)

        attrs['first_name'] = first_name
        attrs['last_name'] = last_name
        attrs['phone_number'] = (
            attrs.get('phone_number') or attrs.get('phone') or ''
        ).strip()
        attrs.pop('names', None)
        attrs.pop('adult_names', None)
        return attrs

class AdminGuestCreateSerializer(serializers.Serializer):
    """
    One guest submitted from the dashboard's manual entry form.

    First and last name are required; email and phone number are optional.
    The dashboard still submits a single `names` field, which is split into
    the two columns for backward compatibility.
    """

    first_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=255)
    names = serializers.CharField(required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=20)
    phone_number = serializers.CharField(required=False, allow_blank=True, max_length=20)
    category_name = serializers.CharField(required=False, allow_blank=True, max_length=50)
    custom_data = serializers.DictField(required=False, default=dict)

    def validate(self, attrs):
        first_name = (attrs.get('first_name') or '').strip()
        last_name = (attrs.get('last_name') or '').strip()
        legacy_name = (attrs.get('names') or '').strip()

        if not first_name and not last_name and legacy_name:
            first_name, last_name = split_guest_name(legacy_name)

        errors = {}
        if not first_name:
            errors['first_name'] = 'A first name is required.'
        # A legacy single-field name such as "Prince" is accepted as-is; the
        # split just leaves the last name empty.
        if not last_name and not legacy_name:
            errors['last_name'] = 'A last name is required.'
        if errors:
            raise serializers.ValidationError(errors)

        attrs['first_name'] = first_name
        attrs['last_name'] = last_name
        attrs['email'] = (attrs.get('email') or '').strip()
        attrs['phone_number'] = (
            attrs.get('phone_number') or attrs.get('phone') or ''
        ).strip()[:20]
        return attrs