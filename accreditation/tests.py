from datetime import date

from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APITestCase

from .models import AuditLog, CustomUser, Event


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

        event_response = self.client.post(
            '/api/events/',
            {
                'name': 'New event',
                'start_date': date.today().isoformat(),
                'end_date': date.today().isoformat(),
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
