from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from classrooms.models import Building, Classroom
from notifications.models import Notification
from reservations.models import Reservation

User = get_user_model()
PW = 'Str0ng-pass!'


class Base(TestCase):
    def setUp(self):
        self.student = User.objects.create_user('stud', 's@x.com', PW, role='student')
        self.student2 = User.objects.create_user('stud2', 's2@x.com', PW, role='student')
        self.faculty = User.objects.create_user('fac', 'f@x.com', PW, role='faculty')
        self.admin = User.objects.create_user('adm', 'a@x.com', PW, role='admin')
        self.building = Building.objects.create(name='Main')
        self.room = Classroom.objects.create(room_number='101', building=self.building, capacity=30)
        self.day = timezone.localdate() + timedelta(days=3)

    def data(self, **kw):
        d = {'classroom': self.room.pk, 'reservation_date': self.day.isoformat(), 'start_time': '09:00',
             'end_time': '10:00', 'purpose': 'Group Study', 'participants': 10, 'additional_notes': ''}
        d.update(kw)
        return d

    def make(self, user=None, status='pending', start='09:00', end='10:00'):
        return Reservation.objects.create(user=user or self.student, classroom=self.room, reservation_date=self.day,
                                          start_time=start, end_time=end, purpose='x', participants=5, status=status)


class AuthTests(Base):
    def test_login_and_role_redirects(self):
        for user, target in ((self.student, 'dashboard:user'), (self.faculty, 'dashboard:user'), (self.admin, 'dashboard:admin')):
            self.client.logout()
            r = self.client.post(reverse('login'), {'username': user.username, 'password': PW})
            self.assertRedirects(r, reverse('dashboard:home'), fetch_redirect_response=False)
            self.assertRedirects(self.client.get(reverse('dashboard:home')), reverse(target), fetch_redirect_response=False)

    def test_member_cannot_change_locked_profile_fields(self):
        self.student.department = 'BSIT'
        self.student.save()
        self.client.force_login(self.student)
        self.client.post(reverse('profile'), {
            'first_name': 'New', 'last_name': 'Name', 'email': 'hacked@x.com',
            'department': 'Hacked', 'student_or_employee_id': '999'})
        self.student.refresh_from_db()
        self.assertEqual(self.student.first_name, 'New')          # allowed
        self.assertEqual(self.student.email, 's@x.com')           # locked
        self.assertEqual(self.student.department, 'BSIT')         # locked
        self.assertEqual(self.student.student_or_employee_id, '') # locked

    def test_login_with_email(self):
        r = self.client.post(reverse('login'), {'username': 's@x.com', 'password': PW})
        self.assertEqual(r.status_code, 302)

    def test_bad_password_and_inactive(self):
        self.assertEqual(self.client.post(reverse('login'), {'username': 'stud', 'password': 'nope'}).status_code, 200)
        self.student.is_active = False; self.student.save()
        r = self.client.post(reverse('login'), {'username': 'stud', 'password': PW})
        self.assertContains(r, 'deactivated')

    def test_students_blocked_from_admin_pages(self):
        self.client.force_login(self.student)
        for name in ('dashboard:admin', 'classrooms:manage', 'reservations:manage', 'user_list', 'classrooms:add'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.post(reverse('reservations:approve', args=[1])).status_code, 403)

    def test_admin_blocked_from_member_pages_and_anonymous_redirected(self):
        self.assertEqual(self.client.get(reverse('reservations:mine')).status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('reservations:reserve')).status_code, 403)

    def test_profile_cannot_escalate_role(self):
        self.client.force_login(self.student)
        self.client.post(reverse('profile'), {'first_name': 'A', 'last_name': 'B', 'email': 's@x.com',
                                              'role': 'admin', 'is_active': 'on', 'is_superuser': 'on'})
        self.student.refresh_from_db()
        self.assertEqual(self.student.role, 'student')
        self.assertFalse(self.student.is_superuser)


class ReservationRuleTests(Base):
    def post(self, **kw):
        return self.client.post(reverse('reservations:reserve'), self.data(**kw))

    def test_valid_request_is_pending_and_notifies(self):
        self.client.force_login(self.student)
        self.post()
        r = Reservation.objects.get()
        self.assertEqual((r.status, r.user), ('pending', self.student))
        self.assertTrue(Notification.objects.filter(user=self.student, notification_type='submitted').exists())
        self.assertTrue(Notification.objects.filter(user=self.admin, notification_type='new_request').exists())

    def test_overlap_blocked_but_adjacent_allowed(self):
        self.make(status='approved', start='09:00', end='10:00')
        self.client.force_login(self.student2)
        self.post(start_time='09:30', end_time='10:30')
        self.assertEqual(Reservation.objects.count(), 1)
        self.post(start_time='10:00', end_time='11:00')
        self.assertEqual(Reservation.objects.count(), 2)

    def test_pending_also_blocks(self):
        self.make(status='pending')
        self.client.force_login(self.student2)
        self.post()
        self.assertEqual(Reservation.objects.count(), 1)

    def test_cancelled_slot_can_be_rebooked(self):
        self.make(status='cancelled')
        self.client.force_login(self.student2)
        self.post()
        self.assertEqual(Reservation.objects.count(), 2)

    def test_past_date_end_before_start_capacity(self):
        self.client.force_login(self.student)
        self.post(reservation_date=(timezone.localdate() - timedelta(days=1)).isoformat())
        self.post(start_time='11:00', end_time='10:00')
        self.post(participants=31)
        self.assertEqual(Reservation.objects.count(), 0)

    def test_unavailable_room_cannot_be_reserved(self):
        self.room.status = 'maintenance'; self.room.save()
        self.client.force_login(self.student)
        self.post()
        self.assertEqual(Reservation.objects.count(), 0)

    def test_availability_endpoint_uses_backend(self):
        self.make(status='approved')
        self.client.force_login(self.student)
        r = self.client.get(reverse('reservations:check'), {'room': self.room.pk, 'date': self.day.isoformat(),
                                                           'start': '09:15', 'end': '09:45', 'participants': 5})
        self.assertFalse(r.json()['available'])


class AdminWorkflowTests(Base):
    def test_approve_notifies_and_rechecks_conflict(self):
        pending = self.make(user=self.student2, status='pending')
        self.client.force_login(self.admin)
        self.client.post(reverse('reservations:approve', args=[pending.pk]))
        pending.refresh_from_db()
        self.assertEqual(pending.status, 'approved')
        self.assertTrue(Notification.objects.filter(user=self.student2, notification_type='approved').exists())

    def test_cannot_approve_conflicting(self):
        self.make(status='approved')
        other = self.make(user=self.student2, status='pending', start='09:30', end='10:30')
        self.client.force_login(self.admin)
        self.client.post(reverse('reservations:approve', args=[other.pk]))
        other.refresh_from_db()
        self.assertEqual(other.status, 'pending')

    def test_reject_requires_reason(self):
        r = self.make()
        self.client.force_login(self.admin)
        self.client.post(reverse('reservations:reject', args=[r.pk]), {'reason': ''})
        r.refresh_from_db(); self.assertEqual(r.status, 'pending')
        self.client.post(reverse('reservations:reject', args=[r.pk]), {'reason': 'Room is already reserved for another activity'})
        r.refresh_from_db()
        self.assertEqual((r.status, r.rejection_reason), ('rejected', 'Room is already reserved for another activity'))
        self.assertTrue(Notification.objects.filter(user=self.student, notification_type='rejected').exists())

    def test_room_with_history_cannot_be_deleted(self):
        self.make()
        self.client.force_login(self.admin)
        self.client.post(reverse('classrooms:delete', args=[self.room.pk]))
        self.assertTrue(Classroom.objects.filter(pk=self.room.pk).exists())

    def test_admin_can_add_edit_delete_room(self):
        self.client.force_login(self.admin)
        annex = Building.objects.create(name='Annex')
        self.client.post(reverse('classrooms:add'), {'room_number': '202', 'building': annex.pk, 'room_type': 'lecture',
                                                     'capacity': 40, 'status': 'available', 'description': ''})
        room = Classroom.objects.get(room_number='202')
        self.client.post(reverse('classrooms:edit', args=[room.pk]), {'room_number': '202', 'building': annex.pk,
                         'room_type': 'lecture', 'capacity': 55, 'status': 'available', 'description': ''})
        room.refresh_from_db(); self.assertEqual(room.capacity, 55)
        self.client.post(reverse('classrooms:delete', args=[room.pk]))
        self.assertFalse(Classroom.objects.filter(pk=room.pk).exists())

    def test_admin_account_protection(self):
        other_admin = User.objects.create_user('adm2', 'a2@x.com', PW, role='admin')
        self.client.force_login(self.admin)               # non-superuser admin
        self.client.post(reverse('user_toggle', args=[other_admin.pk]))
        other_admin.refresh_from_db(); self.assertTrue(other_admin.is_active)
        self.client.post(reverse('user_toggle', args=[self.student.pk]))
        self.student.refresh_from_db(); self.assertFalse(self.student.is_active)


class OwnershipAndDashboardTests(Base):
    def test_cannot_cancel_or_see_others_reservations(self):
        r = self.make(user=self.student)
        self.client.force_login(self.student2)
        self.assertEqual(self.client.post(reverse('reservations:cancel', args=[r.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('reservations:mine')), f'#{r.pk}')

    def test_owner_can_cancel(self):
        r = self.make()
        self.client.force_login(self.student)
        self.client.post(reverse('reservations:cancel', args=[r.pk]))
        r.refresh_from_db(); self.assertEqual(r.status, 'cancelled')

    def test_dashboard_stats_from_database(self):
        self.make(status='approved'); self.make(status='cancelled', start='11:00', end='12:00')
        self.make(user=self.student2, start='13:00', end='14:00')
        self.client.force_login(self.student)
        ctx = self.client.get(reverse('dashboard:user')).context
        self.assertEqual((ctx['total'], ctx['upcoming_count'], ctx['cancelled']), (2, 1, 1))

    def test_browse_hides_unavailable_and_filters_busy(self):
        Classroom.objects.create(room_number='999', building=self.building, capacity=10, status='unavailable')
        self.make(status='approved')
        self.client.force_login(self.student)
        r = self.client.get(reverse('classrooms:browse'))
        self.assertEqual([x.room_number for g in r.context['groups'] for x in g['rooms']], ['101'])
        r = self.client.get(reverse('classrooms:browse'), {'date': self.day.isoformat(), 'from': '09:00', 'to': '10:00'})
        self.assertEqual(len(r.context['page']), 0)