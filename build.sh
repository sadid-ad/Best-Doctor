#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py seed_medical_search
python manage.py seed_bangladesh_directory
python manage.py seed_sample_doctors
python manage.py ensure_admin

