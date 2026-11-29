# Database design

```mermaid
erDiagram
    Division ||--o{ District : contains
    District ||--o{ Upazila : contains
    Upazila ||--o{ Area : contains
    Specialty ||--o{ Doctor : classifies
    User ||--o| Doctor : owns
    Hospital ||--o{ Chamber : hosts
    Doctor ||--o{ Chamber : operates
    Chamber ||--o{ Schedule : opens
    Chamber ||--o{ Appointment : receives
    User ||--o{ Appointment : requests
    Doctor ||--o{ Review : receives
    User ||--o{ Review : writes
    Doctor ||--o{ Subscription : holds
    Plan ||--o{ Subscription : sets
    Subscription ||--o{ Payment : bills
```

Unicode slugs identify directory entries. Unique patient/doctor pairs constrain favorites and reviews. A partial unique constraint protects active bookings per chamber and start time. Calendar rules use weekday and local opening/closing times. User contact details for moderation and supporting files stay outside public serializers. Historical appointments and billing records protect their parents from deletion.


## Patient platform additions

PatientPlan sets BDT price, duration, sale status, merchant instructions and feature flags. PatientPayment snapshots price and duration for one patient and plan. Only a verified settlement creates its one-to-one PatientSubscription. PaymentTransaction records each receipt and review action. A settled or refunded provider reference cannot be settled again. Doctor listing subscriptions and their receipts retain their original relationships.

Disease and Symptom have many-to-many specialty mappings, bilingual labels, synonyms and urgency flags. Diseases may link to symptoms. A chamber derives district/division from its upazila and may specify an area. DoctorLeave applies across chambers. Active bookings reserve a half-hour in the doctor's shared calendar. AppointmentStatusHistory stores the actor, status and scheduled time. Review links one completed appointment to one submission. Historical reviews keep their original rows and may have an unknown appointment. Ratings dimensions are optional for backward compatibility.
