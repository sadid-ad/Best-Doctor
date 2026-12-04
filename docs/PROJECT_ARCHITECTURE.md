# Project architecture

The Django project runs from manage.py. The config package mounts routes, settings and versioned APIs. accounts owns users, directory owns locations, specialties, hospitals, doctors, approval requests and schedules, care owns bookings, reviews and favorites, billing owns commercial records, and publishing owns editorial content and inbound messages. Django templates inherit a shared header, banner and footer. Static assets are separate from uploaded media and private verification documents.

Use Django sessions for forms, DRF authentication for private API records and Django permissions for operational work. Run migrations against PostgreSQL before serving requests. Use Asia/Dhaka for scheduling and UTC-aware persisted timestamps.


## Patient services

billing/patients.py owns patient entitlements, receipt initiation, staff reconciliation and renewal. Booking and review services in care/services.py are shared by the HTML and DRF entry points. PostgreSQL locks the doctor before checking a new reservation across chambers. The calendar uses Asia/Dhaka, weekly hours, closures, doctor leave and overlapping active visits. care/notifications.py writes in-app events and queues external deliveries in the business transaction. The notify_patients command creates due reminders and processes queued email, WhatsApp and SMS deliveries.

directory/conditions.py maps managed search terms to specialties and published doctors. directory/contact.py validates Bangladesh or international numbers and applies the selected WhatsApp visibility. Click-to-chat opens a draft for the visitor. Official WhatsApp Business API and SMS adapters live in care/channels.py and activate only when configured via environment variables. Payment gateway adapters for SSLCommerz, bKash, Nagad, and Stripe live in billing/gateways.py with server-side callback verification in billing/patients.py.
