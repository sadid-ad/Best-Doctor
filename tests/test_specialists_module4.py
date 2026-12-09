from django.test import TestCase

from directory.models import Doctor, Hospital, Specialty


class SpecialistSearchModule4Tests(TestCase):
    def setUp(self):
        self.cardio, _ = Specialty.objects.get_or_create(
            slug="cardiology", defaults={"name": "Cardiology", "name_bn": "হৃদরোগ"}
        )
        self.ent, _ = Specialty.objects.get_or_create(
            slug="ent", defaults={"name": "ENT", "name_bn": "নাক কান গলা"}
        )
        self.hospital, _ = Hospital.objects.get_or_create(
            slug="dhaka-medical", defaults={"name": "Dhaka Medical"}
        )
        self.doc = Doctor.objects.create(
            name="Dr. Cardio Specialist", slug="dr-cardio-spec",
            registration_id="BMDC-SPEC-1", specialty=self.cardio,
            hospital=self.hospital, status="approved", active=True,
        )

    def test_specialties_page_lists_all_specialties(self):
        Doctor.objects.create(
            name="Dr. Pending Hidden", slug="dr-pending-hidden",
            registration_id="BMDC-SPEC-2", specialty=self.ent,
            hospital=self.hospital, status="pending", active=True,
        )
        resp = self.client.get("/specialties/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, self.cardio.name_bn or self.cardio.name)
        self.assertContains(resp, self.ent.name_bn or self.ent.name)
        self.assertContains(resp, "Dr. Cardio Specialist")
        self.assertNotContains(resp, "Dr. Pending Hidden")

    def test_english_and_bangla_specialist_search(self):
        resp_en = self.client.get("/specialties/", {"q": "Cardiologist"})
        self.assertEqual(resp_en.status_code, 200)
        self.assertIn(self.cardio, resp_en.context["items"])
        self.assertNotIn(self.ent, resp_en.context["items"])

        resp_bn = self.client.get("/specialties/", {"q": "হৃদরোগ বিশেষজ্ঞ"})
        self.assertEqual(resp_bn.status_code, 200)
        self.assertIn(self.cardio, resp_bn.context["items"])

    def test_selecting_specialist_shows_registered_doctors(self):
        resp = self.client.get(f"/specialties/{self.cardio.slug}/")
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Dr. Cardio Specialist")

    def test_no_specialist_found_message(self):
        resp = self.client.get("/specialties/", {"q": "xyznonspecialist999"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["items"].count(), 0)
        content = resp.content.decode()
        self.assertTrue("No Specialist Found" in content or "কোনো বিশেষজ্ঞ পাওয়া যায়নি" in content)
