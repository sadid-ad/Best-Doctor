from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from directory.models import (
    Department,
    District,
    Division,
    Hospital,
    Specialty,
    Upazila,
)


DIVISIONS_DATA = [
    ("Dhaka", "ঢাকা", [
        ("Dhaka", "ঢাকা", [
            ("Dhanmondi", "ধানমন্ডি"),
            ("Gulshan", "গুলশান"),
            ("Banani", "বনানী"),
            ("Mirpur", "মিরপুর"),
            ("Uttara", "উত্তরা"),
            ("Mohammadpur", "মোহাম্মদপুর"),
            ("Shahbagh", "শাহবাগ"),
            ("Panthapath", "পান্থপথ"),
            ("Motijheel", "মতিঝিল"),
            ("Badda", "বাড্ডা"),
            ("Rampura", "রামপুরা"),
            ("Tejgaon", "তেজগাঁও"),
            ("Bashundhara", "বসুন্ধরা"),
            ("Savar", "সাভার"),
            ("Keraniganj", "কেরানীগঞ্জ"),
        ]),
        ("Gazipur", "গাজীপুর", [
            ("Gazipur Sadar", "গাজীপুর সদর"),
            ("Tongi", "টঙ্গী"),
        ]),
        ("Narayanganj", "নারায়ণগঞ্জ", [
            ("Narayanganj Sadar", "নারায়ণগঞ্জ সদর"),
            ("Fatullah", "ফতুল্লা"),
        ]),
        ("Tangail", "টাঙ্গাইল", [("Tangail Sadar", "টাঙ্গাইল সদর")]),
        ("Narsingdi", "নরসিংদী", [("Narsingdi Sadar", "নরসিংদী সদর")]),
        ("Faridpur", "ফরিদপুর", [("Faridpur Sadar", "ফরিদপুর সদর")]),
    ]),
    ("Chattogram", "চট্টগ্রাম", [
        ("Chattogram", "চট্টগ্রাম", [
            ("Panchlaish", "পাঁচলাইশ"),
            ("Agrabad", "আগ্রাবাদ"),
            ("Kotwali", "কোতোয়ালী"),
            ("Nasirabad", "নাসিরাবাদ"),
            ("Halishahar", "হালিশহর"),
        ]),
        ("Cox's Bazar", "কক্সবাজার", [("Cox's Bazar Sadar", "কক্সবাজার সদর")]),
        ("Cumilla", "কুমিল্লা", [("Cumilla Sadar", "কুমিল্লা সদর")]),
        ("Noakhali", "নোয়াখালী", [("Noakhali Sadar", "নোয়াখালী সদর")]),
        ("Feni", "ফেনী", [("Feni Sadar", "ফেনী সদর")]),
    ]),
    ("Sylhet", "সিলেট", [
        ("Sylhet", "সিলেট", [
            ("Sylhet Sadar", "সিলেট সদর"),
            ("Zindabazar", "জিন্দাবাজার"),
            ("Amberkhana", "আম্বরখানা"),
        ]),
        ("Moulvibazar", "মৌলভীবাজার", [("Moulvibazar Sadar", "মৌলভীবাজার সদর")]),
        ("Habiganj", "হবিগঞ্জ", [("Habiganj Sadar", "হবিগঞ্জ সদর")]),
    ]),
    ("Rajshahi", "রাজশাহী", [
        ("Rajshahi", "রাজশাহী", [
            ("Boalia", "বোয়ালিয়া"),
            ("Motihar", "মতিহার"),
            ("Rajshahi Sadar", "রাজশাহী সদর"),
        ]),
        ("Bogura", "বগুড়া", [("Bogura Sadar", "বগুড়া সদর")]),
        ("Pabna", "পাবনা", [("Pabna Sadar", "পাবনা সদর")]),
    ]),
    ("Khulna", "খুলনা", [
        ("Khulna", "খুলনা", [
            ("Sonadanga", "সোনাডাঙ্গা"),
            ("Khalishpur", "খালিশপুর"),
            ("Khulna Sadar", "খুলনা সদর"),
        ]),
        ("Jashore", "যশোর", [("Jashore Sadar", "যশোর সদর")]),
        ("Kushtia", "কুষ্টিয়া", [("Kushtia Sadar", "কুষ্টিয়া সদর")]),
    ]),
    ("Barishal", "বরিশাল", [
        ("Barishal", "বরিশাল", [("Barishal Sadar", "বরিশাল সদর")]),
        ("Patuakhali", "পটুয়াখালী", [("Patuakhali Sadar", "পটুয়াখালী সদর")]),
    ]),
    ("Rangpur", "রংপুর", [
        ("Rangpur", "রংপুর", [("Rangpur Sadar", "রংপুর সদর")]),
        ("Dinajpur", "দিনাজপুর", [("Dinajpur Sadar", "দিনাজপুর সদর")]),
    ]),
    ("Mymensingh", "ময়মনসিংহ", [
        ("Mymensingh", "ময়মনসিংহ", [("Mymensingh Sadar", "ময়মনসিংহ সদর")]),
        ("Jamalpur", "জামালপুর", [("Jamalpur Sadar", "জামালপুর সদর")]),
    ]),
]

HOSPITALS_DATA = [
    ("Dhaka Medical College Hospital", "ঢাকা মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Shahbagh", "Secretariat Road, Shahbagh, Dhaka"),
    ("Bangabandhu Sheikh Mujib Medical University (BSMMU)", "বঙ্গবন্ধু শেখ মুজিব মেডিকেল বিশ্ববিদ্যালয়", "Specialized Hospital", "Shahbagh", "Shahbagh, Dhaka 1000"),
    ("Evercare Hospital Dhaka", "এভারকেয়ার হাসপাতাল ঢাকা", "Private Hospital", "Bashundhara", "Plot 81, Block E, Bashundhara R/A, Dhaka"),
    ("Square Hospital", "স্কয়ার হাসপাতাল", "Private Hospital", "Panthapath", "18/F, Bir Uttam Qazi Nuruzzaman Sarak, Panthapath, Dhaka"),
    ("United Hospital", "ইউনাইটেড হাসপাতাল", "Private Hospital", "Gulshan", "Plot 15, Road 71, Gulshan, Dhaka"),
    ("Labaid Specialized Hospital", "ল্যাবএইড স্পেশালাইজড হাসপাতাল", "Specialized Hospital", "Dhanmondi", "House 06, Road 04, Dhanmondi, Dhaka"),
    ("Ibn Sina Specialized Hospital", "ইবনে সিনা স্পেশালাইজড হাসপাতাল", "Specialized Hospital", "Dhanmondi", "House 68, Road 15/A, Dhanmondi, Dhaka"),
    ("Popular Diagnostic Centre & Hospital", "পপুলার ডায়াগনস্টিক সেন্টার", "Diagnostic Center", "Dhanmondi", "House 16, Road 2, Dhanmondi, Dhaka"),
    ("Green Life Medical College Hospital", "গ্রীন লাইফ মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Dhanmondi", "32 Bir Uttam K.M. Shafiullah Sarak, Dhanmondi, Dhaka"),
    ("National Heart Foundation Hospital", "ন্যাশনাল হার্ট ফাউন্ডেশন হাসপাতাল", "Cardiac Hospital", "Mirpur", "Plot 7/2, Section 2, Mirpur, Dhaka"),
    ("BIRDEM General Hospital", "বারডেম জেনারেল হাসপাতাল", "Specialized Hospital", "Shahbagh", "122 Kazi Nazrul Islam Ave, Shahbagh, Dhaka"),
    ("National Institute of Cancer Research & Hospital", "জাতীয় ক্যান্সার গবেষণা ইনস্টিটিউট", "Cancer Hospital", "Tejgaon", "Mohakhali, Tejgaon, Dhaka"),
    ("Ispahani Islamia Eye Institute & Hospital", "ইস্পাহানি ইসলামিয়া চক্ষু ইনস্টিটিউট", "Eye Hospital", "Tejgaon", "Farmgate, Tejgaon, Dhaka"),
    ("Dhaka Dental College Hospital", "ঢাকা ডেন্টাল কলেজ হাসপাতাল", "Dental Hospital", "Mirpur", "Mirpur 14, Dhaka"),
    ("Asgar Ali Hospital", "আসগর আলী হাসপাতাল", "Private Hospital", "Motijheel", "111/1/A Distillery Road, Gandaria, Dhaka"),
    ("Kurmitola General Hospital", "কুর্মিটোলা জেনারেল হাসপাতাল", "Government Hospital", "Uttara", "Tongi Diversion Road, Cantonment, Dhaka"),
    ("Chittagong Medical College Hospital", "চট্টগ্রাম মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Panchlaish", "K.B. Fazlul Kader Road, Panchlaish, Chattogram"),
    ("Evercare Hospital Chattogram", "এভারকেয়ার হাসপাতাল চট্টগ্রাম", "Private Hospital", "Panchlaish", "H1, Ananna R/A, Oxygen-Kuwaish Road, Chattogram"),
    ("Parkview Hospital Chattogram", "পার্কভিউ হাসপাতাল চট্টগ্রাম", "Private Hospital", "Panchlaish", "94/103 Katalganj Road, Panchlaish, Chattogram"),
    ("Sylhet MAG Osmani Medical College Hospital", "সিলেট এমএজি ওসমানী মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Sylhet Sadar", "Medical Road, Kajolshah, Sylhet"),
    ("Mount Adora Hospital", "মাউন্ট এডোরা হাসপাতাল", "Private Hospital", "Amberkhana", "Nayasarak / Akhalia, Sylhet"),
    ("Rajshahi Medical College Hospital", "রাজশাহী মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Boalia", "Laxmipur, Boalia, Rajshahi"),
    ("Khulna Medical College Hospital", "খুলনা মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Sonadanga", "Boyra, Sonadanga, Khulna"),
    ("Sher-e-Bangla Medical College Hospital", "শের-ই-বাংলা মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Barishal Sadar", "Band Road, Barishal"),
    ("Rangpur Medical College Hospital", "রংপুর মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Rangpur Sadar", "Dhap, Rangpur"),
    ("Mymensingh Medical College Hospital", "ময়মনসিংহ মেডিকেল কলেজ হাসপাতাল", "Medical College Hospital", "Mymensingh Sadar", "Charpara, Mymensingh"),
]

DEPARTMENTS_AND_SPECIALTIES = [
    ("Internal Medicine", "মেডিসিন বিভাগ", [
        ("Medicine", "মেডিসিন"),
        ("Gastroenterology", "গ্যাস্ট্রোএন্টারোলজি"),
        ("Endocrinology", "হরমোন ও ডায়াবেটিস"),
        ("Pulmonology", "বক্ষব্যাধি"),
    ]),
    ("Cardiology & Thoracic", "হৃদরোগ বিভাগ", [
        ("Cardiology", "কার্ডিওলজি"),
    ]),
    ("Neurosciences", "স্নায়ুরোগ বিভাগ", [
        ("Neurology", "নিউরোলজি"),
        ("Psychiatry", "মানসিক রোগ"),
    ]),
    ("Women & Child Health", "মা ও শিশু বিভাগ", [
        ("Gynecology & Obstetrics", "গাইনি ও প্রসূতি"),
        ("Pediatrics", "শিশু রোগ"),
    ]),
    ("Surgery & Orthopedics", "সার্জারি ও অর্থোপেডিক্স", [
        ("General Surgery", "জেনারেল সার্জারি"),
        ("Orthopedics", "অর্থোপেডিক্স"),
        ("Urology", "ইউরোলজি"),
    ]),
    ("Eye, ENT & Dental", "চক্ষু, নাক-কান-গলা ও ডেন্টাল", [
        ("Ophthalmology", "চক্ষু রোগ"),
        ("ENT", "নাক-কান-গলা"),
        ("Dentistry", "ডেন্টাল"),
        ("Dermatology", "চর্ম ও যৌন রোগ"),
    ]),
]


class Command(BaseCommand):
    help = "Idempotently seed Bangladesh divisions, districts, upazilas, hospitals, departments, and specialties."

    @transaction.atomic
    def handle(self, *args, **options):
        upazila_by_name = {}
        div_count = dist_count = upz_count = 0

        for div_name, div_bn, districts in DIVISIONS_DATA:
            div_slug = slugify(div_name)
            div, created = Division.objects.get_or_create(
                slug=div_slug,
                defaults={"name": div_name, "name_bn": div_bn},
            )
            div_count += int(created)
            for dist_name, dist_bn, upazilas in districts:
                dist_slug = slugify(f"{div_name}-{dist_name}")
                dist, created = District.objects.get_or_create(
                    slug=dist_slug,
                    defaults={"name": dist_name, "name_bn": dist_bn, "division": div},
                )
                dist_count += int(created)
                for upz_name, upz_bn in upazilas:
                    upz_slug = slugify(f"{dist_name}-{upz_name}")
                    upz, created = Upazila.objects.get_or_create(
                        slug=upz_slug,
                        defaults={"name": upz_name, "name_bn": upz_bn, "district": dist},
                    )
                    upz_count += int(created)
                    upazila_by_name[upz_name] = upz

        hosp_count = 0
        for name, name_bn, kind, upz_name, address in HOSPITALS_DATA:
            slug = slugify(name)
            _, created = Hospital.objects.get_or_create(
                slug=slug,
                defaults={
                    "name": name,
                    "name_bn": name_bn,
                    "kind": kind,
                    "location": upazila_by_name.get(upz_name),
                    "address": address,
                    "verified": True,
                },
            )
            hosp_count += int(created)

        dept_count = spec_count = 0
        for dept_name, dept_bn, specs in DEPARTMENTS_AND_SPECIALTIES:
            dept, created = Department.objects.get_or_create(
                slug=slugify(dept_name),
                defaults={"name": dept_name, "name_bn": dept_bn},
            )
            dept_count += int(created)
            for spec_name, spec_bn in specs:
                spec, created = Specialty.objects.get_or_create(
                    slug=slugify(spec_name),
                    defaults={"name": spec_name, "name_bn": spec_bn, "department": dept},
                )
                if not created and spec.department is None:
                    spec.department = dept
                    spec.save(update_fields=["department"])
                spec_count += int(created)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded: +{div_count} divisions, +{dist_count} districts, +{upz_count} upazilas, "
                f"+{hosp_count} hospitals, +{dept_count} departments, +{spec_count} specialties."
            )
        )
