from django.db import migrations


def add_content(apps, schema_editor):
    article = apps.get_model("publishing", "Article")
    for kind, slug, title, body in [
        ("services", "clinic-visit", "চেম্বারে পরামর্শ", "ডাক্তার ডিরেক্টরিতে Consultation থেকে In-Clinic Visit নির্বাচন করুন। প্রোফাইলে চেম্বারের ঠিকানা, সময়সূচি ও ফি দেখুন। অনলাইন বুকিং চালু থাকলে একটি সময় বেছে নিয়ে অনুরোধ পাঠাতে পারবেন।"),
        ("services", "remote-consultation", "দূর থেকে পরামর্শ", "ডিরেক্টরিতে Telehealth বা Online Video নির্বাচন করলে সেই সুবিধা উল্লেখ করা ডাক্তারদের পাবেন। অ্যাপয়েন্টমেন্টের অনুরোধ পাঠানোর পর চেম্বারের সিদ্ধান্ত ড্যাশবোর্ডে দেখুন।"),
        ("pages", "pediatric-directory-guide", "শিশু বিশেষজ্ঞ খুঁজুন", "বিশেষজ্ঞতার ডিরেক্টরি থেকে নবজাতক ও শিশু বিশেষজ্ঞ নির্বাচন করুন। ডাক্তারের প্রোফাইলে চেম্বারের সময়সূচি ও যোগাযোগের তথ্য পাবেন।"),
        ("pages", "insurance-directory-guide", "বিমা সংক্রান্ত তথ্য", "বিমার আওতায় কোন সেবা পাবেন, তা অ্যাপয়েন্টমেন্টের আগে সংশ্লিষ্ট চেম্বার এবং আপনার বিমা প্রতিষ্ঠানের কাছে নিশ্চিত করুন।"),
    ]:
        article.objects.get_or_create(slug=slug, defaults={"kind": kind, "name": title, "name_bn": title,
                                                          "body": body, "published": True})


class Migration(migrations.Migration):
    dependencies = [("publishing", "0004_navigation_and_help")]
    operations = [migrations.RunPython(add_content, migrations.RunPython.noop)]
