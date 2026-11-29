from django.db import migrations


def populate(apps, schema_editor):
    link = apps.get_model("publishing", "NavigationLink")
    menus = {
        "header": [("ডাক্তার", "/doctors/"), ("হাসপাতাল", "/hospitals/"), ("বিশেষজ্ঞতা", "/specialties/"),
                   ("সেবা", "/services/"), ("ব্লগ", "/blog/"), ("যোগাযোগ", "/contact/"),
                   ("ডাক্তার রেজিস্ট্রেশন", "/doctor-registration/")],
        "footer": [("ডাক্তার ডিরেক্টরি", "/doctors/"), ("ডাক্তার রেজিস্ট্রেশন", "/doctor-registration/"),
                   ("প্রায়শই জিজ্ঞাসিত প্রশ্ন", "/faq/"), ("যোগাযোগ", "/contact/")],
    }
    for placement, items in menus.items():
        for index, (label, path) in enumerate(items):
            link.objects.get_or_create(placement=placement, path=path, defaults={"label": label, "position": index})
    article = apps.get_model("publishing", "Article")
    for slug, question, answer in [
        ("find-a-doctor", "এলাকা অনুযায়ী ডাক্তার কীভাবে খুঁজব?", "ডাক্তার ডিরেক্টরিতে বিভাগ, জেলা ও উপজেলা বেছে নিন। প্রয়োজনে বিশেষজ্ঞতা বা হাসপাতাল নির্বাচন করে Apply চাপুন।"),
        ("booking-status", "অ্যাপয়েন্টমেন্ট নিশ্চিত হয়েছে কি না কীভাবে জানব?", "অনুরোধ পাঠানোর পরে ড্যাশবোর্ডে Pending দেখাবে। চেম্বার অনুরোধটি গ্রহণ করলে সেখানে Confirmed দেখাবে।"),
        ("update-a-listing", "নিজের প্রোফাইল কীভাবে সংশোধন করব?", "আপনার অ্যাকাউন্টে সাইন ইন করে ড্যাশবোর্ড থেকে Edit profile নির্বাচন করুন। সংশোধন পাঠানোর পর পর্যালোচনা শেষ হলে তা প্রকাশিত হবে।"),
    ]:
        article.objects.get_or_create(slug=slug, defaults={"name": question, "name_bn": question,
                                      "body": answer, "kind": "faq", "published": True})


class Migration(migrations.Migration):
    dependencies = [("publishing", "0003_navigation")]
    operations = [migrations.RunPython(populate, migrations.RunPython.noop)]
