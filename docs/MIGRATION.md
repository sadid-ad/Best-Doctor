# WordPress import

## Public snapshot imported on 26 November 2026

The source REST API exposed nine doctors, sixteen pages and no published posts. The staged PostgreSQL import contains nine pending doctors with nine portraits, ten chambers, forty-seven weekly opening intervals and sixteen draft pages. The source inventory also preserves specialty, hospital, designation, location and tag terms. The snapshot includes ten referenced images. The development fixture is separate and contributes six publicly visible preview profiles.

```powershell
python manage.py snapshot_wordpress migration/source
python manage.py snapshot_profiles migration/source
python manage.py import_public_snapshot migration/source --dry-run
python manage.py import_public_snapshot migration/source
```

The first two commands read the public source. To keep the captured version, reuse the existing directory for import and choose a new destination for future captures. The second command extracts named profile fields and displayed chamber times. The last two commands operate entirely on local files. Unrecognized schedules remain in profiles.json for review. Check the Bengali URL, location, hours, fees, affiliations and photo against each source profile before approval. Where a doctor has several specialty or hospital associations, the current profile uses the first as primary and retains the complete source arrays in public.json.

For an independently supplied media-library export, use `python manage.py import_portraits mapping.csv media-root --dry-run` with columns doctor_slug and filename. Omit the dry-run flag after checking every mapping.

## Other source formats

Keep an untouched WordPress backup. On staging, obtain a WXR export with all post types, the media library, original page URLs and redirects, plugin field definitions and taxonomy relationships. Request a reviewed UTF-8 doctor/hospital export when plugin metadata is unavailable through public REST. Supply documents and patient data separately through approved private channels.

Run these commands in the virtual environment.

```powershell
python manage.py import_wordpress export.xml --dry-run
python manage.py import_hospitals hospitals.csv --dry-run
python manage.py import_doctors doctors.csv --dry-run
```

Omit --dry-run to commit a transaction. Reimports match slugs. Importing a doctor resets clinical verification and publication to pending. Reconcile existing slugs and take a backup before importing over editorial changes. WXR supports post/page text as drafts and strips HTML. Unsupported types are counted. It does not reconstruct Elementor layouts, private plugin tables, media files, or terms. Preserve the source export for those migrations.

Doctor CSV requires slug, name and specialty_slug. Create referenced specialty rows first. Optional fields include name_bn, degrees, designation, about, tags, services, website, phone, whatsapp, experience, min_fee and max_fee. Hospital CSV requires name and slug and accepts name_bn, address, description, phone, email, website and kind. Blank optional CSV cells preserve existing values.

The development reference fixture derives six names, specialties and photographs from the owner's captures. Its database records are local visual aids. Do not promote the development database to production.

