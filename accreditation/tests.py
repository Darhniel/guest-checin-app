from datetime import date

from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from .models import (
    Accreditation,
    AuditLog,
    CustomUser,
    Event,
    Guest,
    Organizer,
    OrganizerAccreditation,
    UserEventAccess,
)
from .recipe_validation import validate_recipe


class ConsoleRolePermissionTests(APITestCase):
    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email='admin@example.com',
            full_name='Full Admin',
            password='test-password',
            role=CustomUser.ROLE_ADMIN,
        )
        self.supervisor = CustomUser.objects.create_user(
            email='supervisor@example.com',
            full_name='Supervisor',
            password='test-password',
            role=CustomUser.ROLE_SUPERVISOR,
        )
        self.event = Event.objects.create(
            name='Existing event',
            start_date=date.today(),
            end_date=date.today(),
            created_by=self.admin,
        )

    def test_supervisor_can_view_events_but_cannot_create_or_edit_them(self):
        self.client.force_authenticate(user=self.supervisor)

        self.assertEqual(self.client.get('/api/events/').status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.post('/api/events/', {}).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        response = self.client.patch(
            f'/api/events/{self.event.id}/',
            {'name': 'Changed by supervisor'},
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.event.refresh_from_db()
        self.assertEqual(self.event.name, 'Existing event')

    def test_supervisor_cannot_create_ambassadors(self):
        self.client.force_authenticate(user=self.supervisor)

        response = self.client.post('/api/admin/ambassadors/', {})

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_supervisor_cannot_create_console_users_or_event_resources(self):
        self.client.force_authenticate(user=self.supervisor)

        admin_response = self.client.post(
            '/api/admin/admins/',
            {
                'email': 'new-supervisor@example.com',
                'full_name': 'New Supervisor',
                'password': 'test-password',
                'role': CustomUser.ROLE_SUPERVISOR,
            },
            format='json',
        )
        location_response = self.client.post(
            f'/api/events/{self.event.id}/locations/',
            {'name': 'New entrance'},
            format='json',
        )
        category_response = self.client.post(
            f'/api/events/{self.event.id}/categories/',
            {'name': 'New category'},
            format='json',
        )

        self.assertEqual(admin_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(location_response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(category_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_full_admin_can_create_events_and_ambassadors(self):
        self.client.force_authenticate(user=self.admin)
        organizer = Organizer.objects.first()

        event_response = self.client.post(
            '/api/events/',
            {
                'name': 'New event',
                'start_date': date.today().isoformat(),
                'end_date': date.today().isoformat(),
                'organizer_id': organizer.id,
            },
            format='json',
        )
        ambassador_response = self.client.post(
            '/api/admin/ambassadors/',
            {
                'email': 'ambassador@example.com',
                'full_name': 'New Ambassador',
                'password': 'test-password',
            },
            format='json',
        )

        self.assertEqual(event_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(ambassador_response.status_code, status.HTTP_201_CREATED)

    def test_full_admin_can_create_supervisor_and_get_expected_response(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            '/api/admin/admins/',
            {
                'email': 'new-supervisor@example.com',
                'full_name': 'New Supervisor',
                'password': 'test-password',
                'role': CustomUser.ROLE_SUPERVISOR,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['user']['role'], CustomUser.ROLE_SUPERVISOR)
        self.assertEqual(response.data['user']['first_login'], True)


class AccountDeletionTests(APITestCase):
    """Self-service account deletion (``/api/auth/account/``)."""

    def setUp(self):
        # The deletion endpoint is throttled per user; clear the LocMem cache
        # so one test's failed attempts cannot bleed into the next.
        cache.clear()
        self.ambassador = CustomUser.objects.create_user(
            email='ambassador@example.com',
            full_name='Ambassador',
            password='test-password',
            role=CustomUser.ROLE_AMBASSADOR,
        )
        self.ambassador_id = self.ambassador.pk

    def _delete(self, user, password='test-password'):
        self.client.force_authenticate(user=user)
        return self.client.delete(
            '/api/auth/account/',
            {'password': password},
            format='json',
        )

    def test_user_can_delete_own_account_with_password(self):
        response = self._delete(self.ambassador)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(
            CustomUser.objects.filter(pk=self.ambassador_id).exists()
        )
        # The audit trail survives, without the account's personal data.
        audit = AuditLog.objects.get(action='account_self_delete')
        self.assertIsNone(audit.user)
        self.assertEqual(audit.resource_id, self.ambassador_id)

    def test_post_alias_also_deletes_the_account(self):
        self.client.force_authenticate(user=self.ambassador)

        response = self.client.post(
            '/api/auth/account/',
            {'password': 'test-password'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(
            CustomUser.objects.filter(pk=self.ambassador_id).exists()
        )

    def test_delete_requires_authentication(self):
        response = self.client.delete(
            '/api/auth/account/',
            {'password': 'test-password'},
            format='json',
        )

        self.assertIn(
            response.status_code,
            (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
        )
        self.assertTrue(
            CustomUser.objects.filter(pk=self.ambassador_id).exists()
        )

    def test_delete_requires_the_correct_password(self):
        for payload in ({}, {'password': ''}, {'password': 'wrong-password'}):
            self.client.force_authenticate(user=self.ambassador)
            response = self.client.delete(
                '/api/auth/account/', payload, format='json'
            )
            self.assertEqual(
                response.status_code, status.HTTP_400_BAD_REQUEST
            )

        self.assertTrue(
            CustomUser.objects.filter(pk=self.ambassador_id).exists()
        )

    def test_last_admin_cannot_delete_their_account(self):
        admin = CustomUser.objects.create_user(
            email='only-admin@example.com',
            full_name='Only Admin',
            password='test-password',
            role=CustomUser.ROLE_ADMIN,
        )

        response = self._delete(admin)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(CustomUser.objects.filter(pk=admin.pk).exists())

    def test_admin_who_owns_events_must_transfer_them_first(self):
        admin = CustomUser.objects.create_user(
            email='event-owner@example.com',
            full_name='Event Owner',
            password='test-password',
            role=CustomUser.ROLE_ADMIN,
        )
        # A second admin so the "last admin" guard is not what blocks this.
        CustomUser.objects.create_user(
            email='other-admin@example.com',
            full_name='Other Admin',
            password='test-password',
            role=CustomUser.ROLE_ADMIN,
        )
        event = Event.objects.create(
            name='Owned event',
            start_date=date.today(),
            end_date=date.today(),
            created_by=admin,
        )

        response = self._delete(admin)

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertTrue(CustomUser.objects.filter(pk=admin.pk).exists())
        self.assertTrue(Event.objects.filter(pk=event.pk).exists())


class OrganizerHubTests(APITestCase):
    """Recipe delivery, registry revalidation, mirroring, and report union."""

    def setUp(self):
        self.admin = CustomUser.objects.create_user(
            email='hub-admin@example.com',
            full_name='Hub Admin',
            password='test-password',
            role=CustomUser.ROLE_ADMIN,
        )
        self.ambassador = CustomUser.objects.create_user(
            email='hub-ambassador@example.com',
            full_name='Hub Ambassador',
            password='test-password',
            role=CustomUser.ROLE_AMBASSADOR,
        )
        self.other_ambassador = CustomUser.objects.create_user(
            email='other-ambassador@example.com',
            full_name='Other Ambassador',
            password='test-password',
            role=CustomUser.ROLE_AMBASSADOR,
        )

        # The organizer-hub migration seeds these two rows in the test
        # database; replace them with fixtures so the recipes here are the
        # ones under test.
        Organizer.objects.all().delete()

        self.flyingfish = Organizer.objects.create(
            slug='flyingfish',
            name='Flying Fish',
            api_base_url='https://flyingfish.example/api',
            recipe={
                'schema_version': 1,
                'capabilities': {
                    'staff': True,
                    'gifts': True,
                    'roster_search': True,
                },
                'accreditation': {'scope': 'daily', 'unique': True},
                'roster': {
                    'path': '/guests/',
                    'pagination': 'page_number',
                    'page_size': 1000,
                    'page_param': 'page',
                    'items_field': 'results',
                },
                'search': {
                    'path': '/accreditation/search/',
                    'query_param': 'q',
                    'min_length': 2,
                    'field_params': {'q': 'q'},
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
                    'manual_name': None,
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
            },
        )
        self.ofada = Organizer.objects.create(
            slug='ofada',
            name='Ofada Rice Day',
            api_base_url='https://ofada.example/api/v1',
            recipe={
                'schema_version': 1,
                'capabilities': {
                    'staff': False,
                    'gifts': False,
                    'roster_search': True,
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
                    'field_params': {'q': 'q'},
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
                    'manual_name': None,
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
            },
        )

        self.event = Event.objects.create(
            name='Flying Fish Event',
            start_date=date.today(),
            end_date=date.today(),
            created_by=self.admin,
            organizer=self.flyingfish,
        )
        self.unbound_event = Event.objects.create(
            name='Unbound Event',
            start_date=date.today(),
            end_date=date.today(),
            created_by=self.admin,
        )
        UserEventAccess.objects.create(event=self.event, user=self.ambassador)

    def _accreditation_body(self, **overrides):
        body = {
            'guest_external_id': '4668',
            'guest_name': 'Favour Ayeni',
            'code': 'OFADA-AAELMD',
            'accredited_at': '2026-12-08T14:03:00Z',
            'source': 'scan',
            'idempotency_key': f'{self.event.id}:4668:lifetime',
        }
        body.update(overrides)
        return body

    def test_event_create_requires_an_organizer(self):
        self.client.force_authenticate(user=self.admin)
        payload = {
            'name': 'New Event',
            'start_date': date.today().isoformat(),
            'end_date': date.today().isoformat(),
        }

        response = self.client.post('/api/events/', payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('organizer_id', response.data)

        payload['organizer_id'] = self.ofada.id
        response = self.client.post('/api/events/', payload, format='json')

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['organizer']['slug'], 'ofada')

    def test_editing_an_unbound_event_requires_an_organizer(self):
        self.client.force_authenticate(user=self.admin)
        url = f'/api/events/{self.unbound_event.id}/'

        response = self.client.patch(url, {'name': 'Renamed'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('organizer_id', response.data)

        response = self.client.patch(
            url,
            {'name': 'Renamed', 'organizer_id': self.ofada.id},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['organizer']['slug'], 'ofada')

    def test_event_recipe_returns_the_organizer_binding(self):
        self.client.force_authenticate(user=self.ambassador)

        response = self.client.get(f'/api/events/{self.event.id}/recipe/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['event_id'], self.event.id)
        self.assertEqual(response.data['organizer']['slug'], 'flyingfish')
        self.assertEqual(
            response.data['api']['base_url'], self.flyingfish.api_base_url
        )
        self.assertIn('version', response.data)

    def test_recipe_is_hidden_from_unassigned_ambassadors(self):
        self.client.force_authenticate(user=self.other_ambassador)

        response = self.client.get(f'/api/events/{self.event.id}/recipe/')

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_unbound_event_returns_unsupported_organizer(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.get(
            f'/api/events/{self.unbound_event.id}/recipe/'
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['error'], 'unsupported_organizer')

    def test_registry_revalidates_with_an_etag(self):
        self.client.force_authenticate(user=self.ambassador)

        first = self.client.get('/api/organizer-recipes/')

        self.assertEqual(first.status_code, status.HTTP_200_OK)
        self.assertEqual(first.data['count'], 1)
        self.assertEqual(first.data['recipes'][0]['organizer']['slug'], 'flyingfish')

        etag = first['ETag']
        self.assertTrue(etag)

        second = self.client.get(
            '/api/organizer-recipes/', HTTP_IF_NONE_MATCH=etag
        )

        self.assertEqual(second.status_code, status.HTTP_304_NOT_MODIFIED)
        self.assertEqual(second['ETag'], etag)

    def test_admin_registry_includes_every_active_organizer(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.get('/api/organizer-recipes/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        slugs = {row['organizer']['slug'] for row in response.data['recipes']}
        self.assertEqual(slugs, {'flyingfish', 'ofada'})

    def test_only_admins_can_create_organizers(self):
        recipe = {
            key: value
            for key, value in self.ofada.recipe.items()
            if key not in ('organizer', 'database', 'api')
        }
        payload = {
            'slug': 'new-organizer',
            'name': 'New Organizer',
            'api_base_url': 'https://new.example/api',
            'recipe': recipe,
        }

        self.client.force_authenticate(user=self.ambassador)
        denied = self.client.post('/api/organizers/', payload, format='json')
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(user=self.admin)
        created = self.client.post('/api/organizers/', payload, format='json')

        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        organizer = Organizer.objects.get(slug='new-organizer')
        self.assertEqual(
            organizer.recipe['database']['filename'],
            'guest_accreditation_new_organizer.db',
        )

    def test_v2_recipe_with_auth_is_accepted_and_auth_is_redacted_from_registry(self):
        self.flyingfish.recipe = {
            **self.flyingfish.recipe,
            'schema_version': 2,
            'api': {
                'auth': {'type': 'bearer', 'token': 'organizer-secret-token'},
            },
            'search': {
                'mode': 'server',
                'path': '/guests/lookup/',
                'query_param': 'q',
                'min_length': 2,
            },
            'responses': {
                **self.flyingfish.recipe['responses'],
                'guest_path': 'guest',
                'print_path': 'print',
            },
            'context_options': {
                'accreditation_point_id': {
                    'label': 'Accreditation point',
                    'required': True,
                    'path': '/points/',
                    'items_path': 'points',
                    'value_path': 'id',
                    'label_path': 'name',
                },
            },
            'activity': {
                'path': '/activity/',
                'items_path': 'events',
            },
            'mapping': {
                'guest': {'name': 'full_name', 'code': 'booking_id'},
                'card': {'token': 'qr_token'},
            },
        }
        self.flyingfish.save(update_fields=['recipe'])

        # Assigned ambassadors get the auth-bearing recipe per event.
        self.client.force_authenticate(user=self.ambassador)
        event_recipe = self.client.get(f'/api/events/{self.event.id}/recipe/')
        self.assertEqual(event_recipe.status_code, status.HTTP_200_OK)
        self.assertEqual(event_recipe.data['schema_version'], 2)
        self.assertEqual(
            event_recipe.data['api']['auth']['token'],
            'organizer-secret-token',
        )

        # The registry list redacts api.auth for non-admin callers.
        registry = self.client.get('/api/organizer-recipes/')
        self.assertEqual(registry.status_code, status.HTTP_200_OK)
        row = next(
            item
            for item in registry.data['recipes']
            if item['organizer']['slug'] == 'flyingfish'
        )
        self.assertNotIn('auth', row['api'])

        # Full admins keep the stored recipe in the admin registry.
        self.client.force_authenticate(user=self.admin)
        admin_registry = self.client.get('/api/organizer-recipes/')
        admin_row = next(
            item
            for item in admin_registry.data['recipes']
            if item['organizer']['slug'] == 'flyingfish'
        )
        self.assertEqual(
            admin_row['api']['auth']['token'],
            'organizer-secret-token',
        )

    def test_organizer_detail_redacts_auth_for_supervisors_and_flags_it(self):
        self.flyingfish.recipe = {
            **self.flyingfish.recipe,
            'schema_version': 2,
            'api': {
                'auth': {'type': 'bearer', 'token': 'organizer-secret-token'},
            },
        }
        self.flyingfish.save(update_fields=['recipe'])
        supervisor = CustomUser.objects.create_user(
            email='hub-supervisor@example.com',
            full_name='Hub Supervisor',
            password='test-password',
            role=CustomUser.ROLE_SUPERVISOR,
        )

        self.client.force_authenticate(user=supervisor)
        response = self.client.get(f'/api/organizers/{self.flyingfish.id}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['auth_redacted'])
        self.assertNotIn('auth', response.data['recipe']['api'])

        self.client.force_authenticate(user=self.admin)
        admin_response = self.client.get(
            f'/api/organizers/{self.flyingfish.id}/'
        )

        self.assertEqual(admin_response.status_code, status.HTTP_200_OK)
        self.assertFalse(admin_response.data['auth_redacted'])
        self.assertEqual(
            admin_response.data['recipe']['api']['auth']['token'],
            'organizer-secret-token',
        )

    def test_v2_recipe_validation_rejects_bad_blocks(self):
        self.client.force_authenticate(user=self.admin)
        recipe = {
            key: value
            for key, value in self.ofada.recipe.items()
            if key not in ('organizer', 'database', 'api')
        }
        recipe.update(
            {
                'schema_version': 2,
                'api': {'auth': {'type': 'api_key', 'in': 'cookie'}},
                'mapping': {'guest': {'not_a_field': 'x'}},
                'search': {'mode': 'roster', 'min_length': 1},
                'context_options': {
                    'point': {'label': 'Point', 'path': '/points/'},
                },
                'activity': {'path': '/activity/', 'items_path': 'events'},
            }
        )
        response = self.client.post(
            '/api/organizers/',
            {
                'slug': 'bad-organizer',
                'name': 'Bad Organizer',
                'api_base_url': 'https://bad.example/api',
                'recipe': recipe,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        detail = ' '.join(response.data['detail'])
        self.assertIn('api.auth', detail)
        self.assertIn('mapping.guest.not_a_field', detail)
        self.assertIn('context_options.point.items_path', detail)

    def test_accreditation_mirror_is_idempotent(self):
        self.client.force_authenticate(user=self.ambassador)
        url = f'/api/organizers/events/{self.event.id}/accreditations/'
        body = self._accreditation_body()

        first = self.client.post(url, body, format='json')
        second = self.client.post(url, body, format='json')

        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(OrganizerAccreditation.objects.count(), 1)

    def test_accreditation_mirror_rejects_a_missing_idempotency_key(self):
        self.client.force_authenticate(user=self.ambassador)
        url = f'/api/organizers/events/{self.event.id}/accreditations/'
        body = self._accreditation_body()
        body.pop('idempotency_key')

        response = self.client.post(url, body, format='json')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_report_unions_native_and_organizer_accreditations(self):
        guest = Guest.objects.create(
            event=self.event,
            first_name='Ada',
            last_name='Native',
            qr_code='qr_codes/stub.png',
        )
        Accreditation.objects.create(
            guest=guest,
            event=self.event,
            verified_by=self.ambassador,
        )
        OrganizerAccreditation.objects.create(
            event=self.event,
            guest_external_id='4668',
            guest_name='Favour Ayeni',
            code='OFADA-AAELMD',
            accredited_at=timezone.now(),
            source=OrganizerAccreditation.SOURCE_SCAN,
            idempotency_key=f'{self.event.id}:4668:lifetime',
            created_by=self.ambassador,
        )

        self.client.force_authenticate(user=self.admin)
        response = self.client.get(f'/api/admin/events/{self.event.id}/report/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        summary = response.data['summary']
        self.assertEqual(summary['total_guests'], 2)
        self.assertEqual(summary['accredited_guests'], 2)
        self.assertEqual(summary['total_checkins'], 2)
        self.assertEqual(summary['organizer_guests'], 1)
        self.assertEqual(summary['organizer_checkins'], 1)
        self.assertEqual(
            {row['source'] for row in summary['sources']},
            {'native', 'organizer'},
        )

        sources = {guest['source'] for guest in response.data['guests']}
        self.assertEqual(sources, {'native', 'organizer'})
        recent_sources = {row['source'] for row in response.data['recent_checkins']}
        self.assertEqual(recent_sources, {'native', 'organizer'})

    def test_reports_list_unions_organizer_accreditations(self):
        """The reports index must include organizer-only check-ins too."""
        OrganizerAccreditation.objects.create(
            event=self.event,
            guest_external_id='9001',
            guest_name='Organizer Only',
            code='OFADA-ZZ9999',
            accredited_at=timezone.now(),
            source=OrganizerAccreditation.SOURCE_SCAN,
            idempotency_key=f'{self.event.id}:9001:lifetime',
            created_by=self.ambassador,
        )

        self.client.force_authenticate(user=self.admin)
        response = self.client.get('/api/admin/reports/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        row = next(
            report
            for report in response.data['reports']
            if report['event']['id'] == self.event.id
        )
        self.assertEqual(row['organizer_guests'], 1)
        self.assertEqual(row['organizer_checkins'], 1)
        self.assertEqual(row['total_guests'], 1)
        self.assertEqual(row['total_checkins'], 1)
        self.assertEqual(row['checked_in_today'], 1)
        self.assertEqual(response.data['totals']['total_checkins'], 1)



class HakunaOrganizerSeedTests(APITestCase):
    """The Hakuna organizer is seeded by migration 0013 with recipe v2."""

    def test_hakuna_organizer_is_seeded_with_a_valid_v2_recipe(self):
        organizer = Organizer.objects.get(slug='hakunamatata')
        self.assertTrue(organizer.is_active)
        self.assertEqual(
            organizer.api_base_url,
            'https://hakunamatata.wristbandsng.com/api/mobile',
        )
        recipe = {
            **organizer.recipe,
            'organizer': {'slug': organizer.slug, 'name': organizer.name},
            'api': {
                **(organizer.recipe.get('api') or {}),
                'base_url': organizer.api_base_url,
            },
        }
        self.assertEqual(recipe['schema_version'], 2)
        self.assertEqual(validate_recipe(recipe), [])
