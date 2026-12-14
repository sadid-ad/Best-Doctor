from datetime import date, time, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from care.models import Appointment, AppointmentPayment
from directory.models import Chamber, Doctor, Hospital, Schedule, Specialty


class AppointmentBookingModule2Tests(TestCase):
    def setUp(self):
        self.specialty, _ = Specialty.objects.get_or_create(slug="ent", defaults={"name": "ENT Specialist"})
        self.hospital, _ = Hospital.objects.get_or_create(slug="dhaka-medical", defaults={"name": "Dhaka Medical"})
        self.doctor = Doctor.objects.create(
            name="Dr. Booking Test", slug="dr-booking-test",
            registration_id="BMDC-BOOK-1", specialty=self.specialty,
            hospital=self.hospital, consultation_types=["In-Clinic Visit"],
            status="approved", active=True,
        )
        self.chamber = Chamber.objects.create(
            doctor=self.doctor, name="Room 302", hospital=self.hospital,
            address="Dhaka Medical, Block B", fee=800, active=True,
        )
        self.target_date = timezone.localdate() + timedelta(days=2)
        Schedule.objects.create(
            chamber=self.chamber, weekday=self.target_date.weekday(),
            opens=time(10, 0), closes=time(13, 0),
        )

    def test_complete_appointment_booking_and_double_booking_prevention(self):
        url = reverse("book-appointment", args=[self.doctor.slug])
        # Step 1-4: Chamber + Date + Time selection
        resp = self.client.get(url, {
            "chamber": self.chamber.pk,
            "date": self.target_date.isoformat(),
            "time": "10:00",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Room 302")

        # Step 4 -> 5: Submit required patient information only
        form_data = {
            "chamber": self.chamber.pk,
            "start": f"{self.target_date.isoformat()}T10:00:00",
            "name": "Rahim Uddin",
            "phone": "+8801712345678",
            "age": "32",
            "gender": "Male",
            "consultation": "In-Clinic Visit",
            "visit": "New patient",
            "action": "review",
        }
        review_resp = self.client.post(url, form_data)
        self.assertEqual(review_resp.status_code, 200)
        self.assertContains(review_resp, "Rahim Uddin")

        # Extract signed quote from review page
        quote = review_resp.context["quote"]
        pay_data = {**form_data, "action": "pay", "quote": quote}
        pay_resp = self.client.post(url, pay_data)
        self.assertEqual(pay_resp.status_code, 302)

        booking = Appointment.objects.get(chamber=self.chamber)
        self.assertEqual(booking.status, "pending")
        self.assertEqual(booking.name, "Rahim Uddin")
        payment = AppointmentPayment.objects.get(appointment=booking)
        self.assertEqual(payment.status, "pending")
        self.assertEqual(payment.amount, 800)

        # Double booking the same slot must be blocked
        dup_resp = self.client.get(url, {
            "chamber": self.chamber.pk,
            "date": self.target_date.isoformat(),
            "time": "10:00",
        })
        self.assertContains(dup_resp, "উপলভ্য নয়" if "উপলভ্য নয়" in dup_resp.content.decode() else "no longer available")

        # Checkout page shows pending hold before payment
        checkout_resp = self.client.get(pay_resp.url)
        self.assertEqual(checkout_resp.status_code, 200)
        self.assertContains(checkout_resp, f"#{booking.pk}")
        self.assertContains(checkout_resp, "Room 302")
        self.assertContains(checkout_resp, "800")

    def test_booking_outside_schedule_rejected(self):
        url = reverse("book-appointment", args=[self.doctor.slug])
        resp = self.client.get(url, {
            "chamber": self.chamber.pk,
            "date": self.target_date.isoformat(),
            "time": "22:00",
        })
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context["slot_unavailable"])

    def test_step2_date_cards_reflect_doctor_chamber_schedule(self):
        # Second chamber with different schedule (e.g. +3 days, 15:00-18:00)
        chamber2 = Chamber.objects.create(
            doctor=self.doctor, name="Evening Chamber", hospital=self.hospital,
            address="Dhaka", fee=1000, active=True,
        )
        day2 = timezone.localdate() + timedelta(days=3)
        Schedule.objects.create(
            chamber=chamber2, weekday=day2.weekday(),
            opens=time(15, 0), closes=time(18, 0),
        )
        url = reverse("book-appointment", args=[self.doctor.slug])
        resp = self.client.get(url, {"chamber": chamber2.pk})
        self.assertEqual(resp.status_code, 200)
        days = resp.context["calendar_days"]
        self.assertTrue(any(d["iso"] == day2.isoformat() and d["count"] == 6 for d in days))
        self.assertContains(resp, "dt-date-card")
        self.assertContains(resp, "dt-show-more-btn")
