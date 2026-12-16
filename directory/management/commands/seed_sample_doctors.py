from datetime import time
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import User
from directory.models import (
    Chamber,
    Department,
    Doctor,
    Hospital,
    Schedule,
    Specialty,
    Upazila,
)


class Command(BaseCommand):
    help = "Seed 2 complete sample doctors with hospitals, chambers, and schedules."

    @transaction.atomic
    def handle(self, *args, **options):
        if (
            Hospital.objects.count() == 0
            or Upazila.objects.count() == 0
            or Specialty.objects.count() == 0
        ):
            call_command("seed_bangladesh_directory")

        cardiology = Specialty.objects.filter(slug="cardiology").first() or Specialty.objects.first()
        medicine = Specialty.objects.filter(slug="medicine").first() or cardiology
        gynae = (
            Specialty.objects.filter(slug__icontains="gynecology").first()
            or Specialty.objects.filter(name__icontains="Gynecology").first()
            or cardiology
        )
        endocrinology = Specialty.objects.filter(slug="endocrinology").first() or medicine

        dept_cardio = Department.objects.filter(name__icontains="Cardiology").first()
        dept_women = Department.objects.filter(name__icontains="Women").first()

        evercare = (
            Hospital.objects.filter(name__icontains="Evercare Hospital Dhaka").first()
            or Hospital.objects.first()
        )
        ibn_sina = (
            Hospital.objects.filter(name__icontains="Ibn Sina").first()
            or evercare
        )
        dmch = (
            Hospital.objects.filter(name__icontains="Dhaka Medical College Hospital").first()
            or evercare
        )
        green_life = (
            Hospital.objects.filter(name__icontains="Green Life").first()
            or dmch
        )

        bashundhara = (
            Upazila.objects.filter(name__iexact="Bashundhara").first()
            or (evercare.location if evercare else None)
            or Upazila.objects.first()
        )
        dhanmondi = (
            Upazila.objects.filter(name__iexact="Dhanmondi").first()
            or (ibn_sina.location if ibn_sina else None)
            or bashundhara
        )
        shahbagh = (
            Upazila.objects.filter(name__iexact="Shahbagh").first()
            or (dmch.location if dmch else None)
            or bashundhara
        )

        # Ensure hospital departments include the doctors' specialties
        if evercare and cardiology:
            evercare.departments.add(cardiology)
            if medicine:
                evercare.departments.add(medicine)
        if ibn_sina and cardiology:
            ibn_sina.departments.add(cardiology)
        if dmch and gynae:
            dmch.departments.add(gynae)
        if green_life and gynae:
            green_life.departments.add(gynae)

        # ------------------------------------------------------------------
        # Sample Doctor 1: Dr. Mahfuzur Rahman (Cardiology)
        # ------------------------------------------------------------------
        user1, created1 = User.objects.get_or_create(
            username="dr_mahfuz",
            defaults={
                "email": "dr.mahfuz@bestdoctors.com.bd",
                "first_name": "Mahfuzur",
                "last_name": "Rahman",
                "phone": "+8801711223301",
                "gender": "Male",
                "role": "doctor",
                "is_active": True,
                "awaiting_activation": False,
                "email_verified": True,
                "phone_verified": True,
            },
        )
        if created1:
            user1.set_unusable_password()
            user1.save()

        doc1, _ = Doctor.objects.get_or_create(
            slug="dr-mahfuzur-rahman",
            defaults={
                "owner": user1,
                "name": "Dr. Mahfuzur Rahman",
                "name_bn": "ডা. মাহফুজুর রহমান",
                "specialty": cardiology,
                "department": dept_cardio,
                "hospital": evercare,
                "location": bashundhara,
                "designation": "Senior Consultant & Interventional Cardiologist",
                "degrees": "MBBS (DMC), MD (Cardiology), FCPS (Medicine), FSCAI (USA)",
                "experience": 16,
                "gender": "Male",
                "languages": "Bengali, English",
                "sub_specialty": "Interventional Cardiology & Heart Failure",
                "about": (
                    "Senior Consultant Cardiologist with 16+ years of clinical experience in "
                    "coronary angiography, angioplasty, echocardiography, and preventive heart care."
                ),
                "qualifications": (
                    "MBBS from Dhaka Medical College; MD (Cardiology) from NICVD; "
                    "FCPS (Medicine) from BCPS; Fellowship in Interventional Cardiology."
                ),
                "career": (
                    "Former Associate Professor of Cardiology at BSMMU. Currently serving as "
                    "Senior Consultant at Evercare Hospital Dhaka."
                ),
                "services": (
                    "ECG & Echocardiogram, Coronary Angiogram & Stenting, "
                    "Hypertension & Cholesterol Care, Heart Failure Clinic, Pacemaker Follow-up"
                ),
                "tags": "heart, chest pain, bp, hypertension, ecg, angiogram, cardiologist",
                "phone": "+8801711223301",
                "whatsapp": "8801711223301",
                "whatsapp_access": "public",
                "min_fee": 1200,
                "max_fee": 1500,
                "consultation_types": ["In-Clinic Visit", "Video Consultation"],
                "status": "approved",
                "active": True,
                "verified": True,
                "featured": True,
                "registration_id": "BMDC-A-41205",
                "review_name": "Dr. Mahfuzur Rahman",
                "review_email": "dr.mahfuz@bestdoctors.com.bd",
            },
        )
        if medicine and medicine != cardiology:
            doc1.additional_specialties.add(medicine)

        c1_main, _ = Chamber.objects.get_or_create(
            doctor=doc1,
            name="Evercare Hospital Dhaka — Cardiology OPD",
            defaults={
                "hospital": evercare,
                "address": "Plot 81, Block E, Bashundhara R/A, Room 402, Dhaka",
                "phone": "+8801711223301",
                "fee": 1500,
                "location": bashundhara,
                "instructions": "Bring previous ECG, Echo, and blood lipid reports.",
                "active": True,
                "whatsapp": "8801711223301",
                "whatsapp_access": "public",
            },
        )
        for day in (6, 0, 1, 2, 3):  # Sun-Thu
            Schedule.objects.get_or_create(
                chamber=c1_main, weekday=day, opens=time(10, 0), closes=time(14, 0)
            )

        c1_eve, _ = Chamber.objects.get_or_create(
            doctor=doc1,
            name="Ibn Sina Specialized Hospital — Evening Chamber",
            defaults={
                "hospital": ibn_sina,
                "address": "House 68, Road 15/A, Dhanmondi, Dhaka",
                "phone": "+8801711223301",
                "fee": 1200,
                "location": dhanmondi,
                "instructions": "Serial booking opens 1 hour before evening session.",
                "active": True,
                "whatsapp": "8801711223301",
                "whatsapp_access": "public",
            },
        )
        for day in (5, 0, 2):  # Sat, Mon, Wed
            Schedule.objects.get_or_create(
                chamber=c1_eve, weekday=day, opens=time(17, 0), closes=time(21, 0)
            )

        # ------------------------------------------------------------------
        # Sample Doctor 2: Dr. Nusrat Jahan Chowdhury (Gynecology & Obstetrics)
        # ------------------------------------------------------------------
        user2, created2 = User.objects.get_or_create(
            username="dr_nusrat",
            defaults={
                "email": "dr.nusrat@bestdoctors.com.bd",
                "first_name": "Nusrat Jahan",
                "last_name": "Chowdhury",
                "phone": "+8801811334402",
                "gender": "Female",
                "role": "doctor",
                "is_active": True,
                "awaiting_activation": False,
                "email_verified": True,
                "phone_verified": True,
            },
        )
        if created2:
            user2.set_unusable_password()
            user2.save()

        doc2, _ = Doctor.objects.get_or_create(
            slug="dr-nusrat-jahan-chowdhury",
            defaults={
                "owner": user2,
                "name": "Dr. Nusrat Jahan Chowdhury",
                "name_bn": "ডা. নুসরাত জাহান চৌধুরী",
                "specialty": gynae,
                "department": dept_women,
                "hospital": dmch,
                "location": shahbagh,
                "designation": "Associate Professor & Senior Gynecologist",
                "degrees": "MBBS (DMC), FCPS (Obs & Gynae), MS (Gynecology)",
                "experience": 12,
                "gender": "Female",
                "languages": "Bengali, English",
                "sub_specialty": "High-Risk Pregnancy, Laparoscopic Surgery & Infertility",
                "about": (
                    "Associate Professor of Gynecology & Obstetrics specializing in high-risk "
                    "pregnancy management, painless delivery, PCOS care, and laparoscopic surgery."
                ),
                "qualifications": (
                    "MBBS from Dhaka Medical College; FCPS (Obs & Gynae) from BCPS; "
                    "MS in Gynecology from BSMMU."
                ),
                "career": (
                    "Associate Professor at Dhaka Medical College Hospital and Visiting "
                    "Consultant at Green Life Medical College Hospital."
                ),
                "services": (
                    "Antenatal & Postnatal Care, High-Risk Pregnancy, PCOS & Hormonal Care, "
                    "Infertility Counseling, Laparoscopic Gynecologic Surgery"
                ),
                "tags": "pregnancy, gynae, pcos, infertility, women health, delivery",
                "phone": "+8801811334402",
                "whatsapp": "8801811334402",
                "whatsapp_access": "public",
                "min_fee": 1000,
                "max_fee": 1200,
                "consultation_types": ["In-Clinic Visit", "Video Consultation"],
                "status": "approved",
                "active": True,
                "verified": True,
                "featured": True,
                "registration_id": "BMDC-A-52890",
                "review_name": "Dr. Nusrat Jahan Chowdhury",
                "review_email": "dr.nusrat@bestdoctors.com.bd",
            },
        )
        if endocrinology and endocrinology != gynae:
            doc2.additional_specialties.add(endocrinology)

        c2_main, _ = Chamber.objects.get_or_create(
            doctor=doc2,
            name="Dhaka Medical College Hospital — Gynae Consultation Unit",
            defaults={
                "hospital": dmch,
                "address": "Secretariat Road, Shahbagh, Gynae Block Room 208, Dhaka",
                "phone": "+8801811334402",
                "fee": 1000,
                "location": shahbagh,
                "instructions": "Please bring ultrasound and antenatal checkup records.",
                "active": True,
                "whatsapp": "8801811334402",
                "whatsapp_access": "public",
            },
        )
        for day in (6, 1, 3):  # Sun, Tue, Thu
            Schedule.objects.get_or_create(
                chamber=c2_main, weekday=day, opens=time(9, 0), closes=time(13, 0)
            )

        c2_eve, _ = Chamber.objects.get_or_create(
            doctor=doc2,
            name="Green Life Medical College Hospital — Evening Chamber",
            defaults={
                "hospital": green_life,
                "address": "32 Bir Uttam KM Shafiullah Sarak, Green Road, Room 310, Dhaka",
                "phone": "+8801811334402",
                "fee": 1200,
                "location": dhanmondi,
                "instructions": "Appointment recommended for evening consultations.",
                "active": True,
                "whatsapp": "8801811334402",
                "whatsapp_access": "public",
            },
        )
        for day in (5, 0, 2):  # Sat, Mon, Wed
            Schedule.objects.get_or_create(
                chamber=c2_eve, weekday=day, opens=time(18, 0), closes=time(21, 30)
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded sample doctors: {doc1.name} (id={doc1.pk}) and {doc2.name} (id={doc2.pk})"
            )
        )
