"""Seed the Hakuna Matata organizer (recipe schema v2).

The app bundles the same recipe as an offline fallback. Binding any existing
Hakuna event to this organizer here fixes the earlier default binding created
before the organizer existed; future events are bound from the dashboard.
"""

from django.db import migrations


HAKUNA_RECIPE = {
    'schema_version': 2,
    'database': {
        'key': 'hakunamatata',
        'filename': 'guest_accreditation_hakunamatata.db',
    },
    'api': {'auth': {'type': 'none'}},
    'capabilities': {
        'staff': False,
        'gifts': False,
        'roster_search': True,
    },
    'accreditation': {'scope': 'daily', 'unique': False},
    'roster': {
        'path': '/guests/',
        'pagination': 'limit_offset',
        'page_size': 100,
        'limit_param': 'limit',
        'offset_param': 'offset',
        'items_path': 'guests',
        'total_path': 'count',
        'enrich': {
            'path': '/guests/{code}/',
            'response_path': 'guest',
        },
    },
    'search': {
        'mode': 'server',
        'path': '/guests/',
        'query_param': 'q',
        'min_length': 2,
        'field_params': {
            'q': 'q',
            'unique_code': 'q',
            'name': 'q',
            'email': 'q',
            'phone': 'q',
            'guest_id': 'booking_id',
        },
    },
    'lookup': {
        'path': '/card/{code}/',
        'guest_path': 'guest',
        'card_path': 'card',
    },
    'mapping': {
        'guest': {
            'id': 'id',
            'name': 'full_name',
            'code': 'booking_id',
            'cards': 'cards',
            'used_days': 'used_accreditation_days',
            'remaining_days': 'remaining_accreditation_days',
            'can_accredit': 'can_be_accredited',
            'package_type': 'package_type',
            'booking_status': 'booking_status',
            'photo_url': 'photo_url',
        },
        'card': {
            'token': 'qr_token',
            'name': 'member_name',
            'type': 'member_type',
            'used_days': 'used_accreditation_days',
            'remaining_days': 'remaining_accreditation_days',
            'can_accredit': 'can_be_accredited',
            'photo_url': 'photo_url',
        },
    },
    'context_options': {
        'accreditation_point_id': {
            'label': 'Accreditation point',
            'description': 'Choose where this guest is being accredited.',
            'required': True,
            'path': '/accreditation-points/',
            'items_path': 'points',
            'value_path': 'id',
            'label_path': 'name',
        },
    },
    'activity': {
        'path': '/activity-log/',
        'items_path': 'events',
        'id_path': 'id',
        'name_path': 'name',
        'point_path': 'accreditation_point',
        'time_path': 'time',
        'accredited_at_path': 'accredited_at',
        'ok_path': 'ok',
    },
    'code': {'field': 'unique_code', 'aliases': ['booking_id', 'qr_token']},
    'endpoints': {
        'scan': {
            'method': 'POST',
            'path': '/checkin/',
            'body': {
                'unique_code': '{code}',
                'accreditation_point_id': '{accreditation_point_id}',
            },
        },
        'manual': {
            'method': 'POST',
            'path': '/checkin/',
            'body': {
                'guest_id': '{guest_id}',
                'accreditation_point_id': '{accreditation_point_id}',
            },
        },
        'manual_name': None,
        'gift': None,
        'gift_status': None,
        'staff_list': None,
        'staff_lookup': None,
        'staff_accredit': None,
    },
    'responses': {
        'guest_path': 'guest',
        'message_path': 'message',
        'print_path': 'print',
        'accredited_at_path': 'accreditation.accredited_at',
        'already_status': [409],
        'already_codes': ['is_already_accredited'],
        'already_paths': [],
        'conflict_codes': [],
    },
    'time': {
        'timezone': 'Africa/Lagos',
        'utc_offset_minutes': 60,
        'date_format': 'iso',
    },
}


def seed_hakuna(apps, schema_editor):
    Organizer = apps.get_model('accreditation', 'Organizer')
    Event = apps.get_model('accreditation', 'Event')

    hakuna, _ = Organizer.objects.update_or_create(
        slug='hakunamatata',
        defaults={
            'name': 'Hakuna Matata',
            'api_base_url': 'https://hakunamatata.wristbandsng.com/api/mobile',
            'recipe': HAKUNA_RECIPE,
            'is_active': True,
        },
    )
    Event.objects.filter(name__icontains='hakuna').update(organizer=hakuna)


def unseed_hakuna(apps, schema_editor):
    Organizer = apps.get_model('accreditation', 'Organizer')
    Event = apps.get_model('accreditation', 'Event')

    hakuna = Organizer.objects.filter(slug='hakunamatata').first()
    if hakuna is None:
        return
    fallback = Organizer.objects.filter(slug='flyingfish').first()
    Event.objects.filter(organizer=hakuna).update(organizer=fallback)
    hakuna.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('accreditation', '0012_remove_undo_recipe_flag'),
    ]

    operations = [
        migrations.RunPython(seed_hakuna, unseed_hakuna),
    ]
