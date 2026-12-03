from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest import skipUnless
from django.core.exceptions import ValidationError
from django.db import connection, close_old_connections, connections
from django.test import TransactionTestCase
from django.utils import timezone
from accounts.models import User
from billing.models import PatientPlan
from billing.patients import submit_receipt, reconcile_patient
from care.models import Appointment
from care.services import reserve
from directory.models import Doctor, Chamber, Specialty, Schedule


@skipUnless(connection.vendor == "postgresql","Uses PostgreSQL row locks and independent transactions")
class ParallelBookings(TransactionTestCase):
    def test_one_doctor_two_chambers_one_start(self):
        staff = User.objects.create_superuser("operator","operator@example.invalid","test-secret")
        plan = PatientPlan.objects.create(label="Test",price_bdt=10,days=30)
        doctor = Doctor.objects.create(name="Test clinician",slug="qa-clinician",specialty=Specialty.objects.create(name="QA",slug="qa-specialty"),status="approved")
        start = (timezone.localtime()+timedelta(days=2)).replace(hour=10,minute=0,second=0,microsecond=0)
        pairs = []
        for i in range(2):
            patient = User.objects.create_user(f"patient{i}",f"patient{i}@example.invalid")
            payment = submit_receipt(patient,plan,"Bank",f"TEST-{i}")
            reconcile_patient(payment.pk,staff,"settled",10)
            chamber = Chamber.objects.create(doctor=doctor,name=f"Site {i}",address="Test",fee=100)
            Schedule.objects.create(chamber=chamber,weekday=start.weekday(),opens="09:00",closes="12:00")
            pairs.append((patient.pk,chamber.pk))
        barrier = Barrier(2)
        def attempt(pair):
            close_old_connections()
            try:
                patient = User.objects.get(pk=pair[0])
                chamber = Chamber.objects.get(pk=pair[1])
                barrier.wait(timeout=10)
                reserve(patient,dict(chamber=chamber,start=start,name="Test",phone="01700000000",visit="New patient",consultation="In clinic"))
                return True
            except ValidationError:
                return False
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertCountEqual(list(workers.map(attempt,pairs)),[True,False])
        self.assertEqual(Appointment.objects.count(),1)
