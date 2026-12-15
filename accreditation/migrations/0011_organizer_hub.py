# Generated for the organizer hub (Phase A).

from django.db import migrations, models
import django.db.models.deletion


FLYINGFISH_RECIPE = {
    'schema_version': 1,
    'database': {'key': 'flyingfish', 'filename': 'guest_accreditation.db'},
    'capabilities': {
        'staff': True,
        'gifts': True,
        'roster_search': True,
        'undo': False,
    },
    'accreditation': {'scope': 'daily', 'unique': False},
    'roster': {
        'path': '/guests/',
        'pagination': 'page_number',
        'page_size': 1000,
        'page_param': 'page',
        'page_size_param': 'page_size',
        'items_field': 'guests',
        'total_field': 'total',
    },
    'search': {
        'path': '/guests/lookup/',
        'query_param': 'q',
        'min_length': 3,
        'field_params': {
            'q': 'q',
            'unique_code': 'unique_code',
            'name': 'name',
            'email': 'email',
            'phone': 'phone',
            'guest_id': 'guest_id',
        },
    },
    'code': {'field': 'unique_code', 'aliases': ['ticket_number']},
    'endpoints': {
        'scan': {
            'method': 'POST',
            'path': '/guests/accredit/',
            'body_field': True,
        },
        'manual': {
            'method': 'POST',
            'path': '/guests/accredit/',
            'body_field': True,
        },
        'gift': {
            'method': 'POST',
            'path': '/gifts/collect/',
            'body_passthrough': True,
        },
        'gift_status': {
            'method': 'GET',
            'path': '/gifts/status/',
            'query': {'{field}': '{value}'},
        },
        'staff_list': {'method': 'GET', 'path': '/staff/'},
        'staff_lookup': {
            'method': 'GET',
            'path': '/staff/lookup/',
            'query': {'unique_code': '{value}'},
        },
        'staff_accredit': {
            'method': 'POST',
            'path': '/staff/accredit/',
            'body': {'unique_code': '{code}'},
            'optional_name': True,
        },
    },
    'responses': {
        'already_status': [409],
        'already_codes': ['already_accredited', 'already_collected'],
        'conflict_codes': [],
    },
    'time': {
        'timezone': 'Africa/Lagos',
        'utc_offset_minutes': 60,
        'date_format': 'iso',
    },
}


OFADA_RECIPE = {
    'schema_version': 1,
    'database': {'key': 'ofada', 'filename': 'guest_accreditation_ofada.db'},
    'capabilities': {
        'staff': False,
        'gifts': False,
        'roster_search': True,
        'undo': False,
    },
    'accreditation': {'scope': 'lifetime', 'unique': True},
    'roster': {
        'path': '/guests/',
        'pagination': 'limit_offset',
        'page_size': 200,
        'limit_param': 'limit',
        'offset_param': 'offset',
        'items_field': 'guests',
        'total_field': 'total',
    },
    'search': {
        'path': '/accreditation/search/',
        'query_param': 'q',
        'min_length': 2,
        'field_params': {
            'q': 'q',
            'unique_code': 'unique_code',
            'name': 'name',
        },
    },
    'code': {'field': 'unique_code', 'aliases': ['code']},
    'endpoints': {
        'scan': {
            'method': 'POST',
            'path': '/accreditation/scan/',
            'body': {'unique_code': '{code}'},
        },
        'manual': {
            'method': 'POST',
            'path': '/accreditation/',
            'body': {'guest_id': '{guest_id}'},
        },
        'manual_name': {
            'method': 'POST',
            'path': '/accreditation/',
            'body': {'name': '{name}'},
        },
        'gift': None,
        'gift_status': None,
        'staff_list': None,
        'staff_lookup': None,
        'staff_accredit': None,
    },
    'responses': {
        'already_status': [409],
        'already_codes': ['is_already_accredited'],
        'conflict_codes': ['multiple_matches'],
    },
    'time': {
        'timezone': 'Africa/Lagos',
        'utc_offset_minutes': 60,
        'date_format': 'dd/mm/yyyy',
    },
}


def seed_organizers(apps, schema_editor):
    Organizer = apps.get_model('accreditation', 'Organizer')
    Event = apps.get_model('accreditation', 'Event')

    flyingfish, _ = Organizer.objects.update_or_create(
        slug='flyingfish',
        defaults={
            'name': 'Flying Fish',
            'api_base_url': 'https://flyingfishsurprisinglygoodsets.com/api',
            'recipe': FLYINGFISH_RECIPE,
            'is_active': True,
        },
    )
    ofada, _ = Organizer.objects.update_or_create(
        slug='ofada',
        defaults={
            'name': 'Ofada Rice Day 8.0',
            'api_base_url': 'https://ofada-rice-day-festival.accredit.vip/api/v1',
            'recipe': OFADA_RECIPE,
            'is_active': True,
        },
    )

    # Event 2 is the live Ofada event; every other event keeps Flying Fish.
    Event.objects.filter(pk=2).update(organizer=ofada)
    Event.objects.exclude(pk=2).update(organizer=flyingfish)


def unseed_organizers(apps, schema_editor):
    Organizer = apps.get_model('accreditation', 'Organizer')
    Event = apps.get_model('accreditation', 'Event')
    Event.objects.update(organizer=None)
    Organizer.objects.filter(slug__in=['flyingfish', 'ofada']).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('accreditation', '0010_alter_customuser_role'),
    ]

    operations = [
        migrations.CreateModel(
            name='Organizer',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('slug', models.SlugField(max_length=64, unique=True)),
                ('name', models.CharField(max_length=255)),
                ('api_base_url', models.URLField(blank=True, max_length=500)),
                ('recipe', models.JSONField(blank=True, default=dict)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.AddField(
            model_name='event',
            name='organizer',
            field=models.ForeignKey(
                blank=True,
                help_text='Organizer whose API serves this event. Null only for legacy rows.',
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='events',
                to='accreditation.organizer',
            ),
        ),
        migrations.CreateModel(
            name='OrganizerAccreditation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('guest_external_id', models.CharField(max_length=64)),
                ('guest_name', models.CharField(blank=True, max_length=255)),
                ('code', models.CharField(blank=True, max_length=255)),
                ('accredited_at', models.DateTimeField()),
                ('source', models.CharField(choices=[('scan', 'Scan'), ('manual', 'Manual')], default='scan', max_length=16)),
                ('idempotency_key', models.CharField(max_length=255)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('created_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='organizer_accreditations', to='accreditation.customuser')),
                ('event', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='organizer_accreditations', to='accreditation.event')),
            ],
            options={
                'ordering': ['-accredited_at'],
            },
        ),
        migrations.AddIndex(
            model_name='organizeraccreditation',
            index=models.Index(fields=['event', 'accredited_at'], name='org_accred_event_time_idx'),
        ),
        migrations.AlterUniqueTogether(
            name='organizeraccreditation',
            unique_together={('event', 'guest_external_id', 'idempotency_key')},
        ),
        migrations.RunPython(seed_organizers, unseed_organizers),
    ]
