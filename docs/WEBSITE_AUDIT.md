# Best Doctor WordPress reference audit

The audit used three owner-supplied full-page captures, the public WordPress snapshot, the extracted public doctor profiles and a read-only request to the live homepage on 26 November 2026. The homepage returned HTTP 200. Its HTML contains menu links to the hospital directory, specialist directory, services, blog, contact, registration, FAQ and General Pediatrics. Some destinations appear with both English and Bengali labels. No production form submissions, payment attempts or authenticated actions were used. [Source homepage](https://bestdoctor.com.bd/) · [Public snapshot](../migration/source/public.json) · [Profile snapshot](../migration/source/profiles.json)

## Public pages

The snapshot contains all sixteen pages returned by the public pages collection. The front page uses WordPress record 208. Record 7 is a separate older page.

| WordPress ID | Source route | Evidence and migration decision |
|---|---|---|
| 208 | / | Bengali directory homepage, doctor search, tags, filters, doctor cards, specialty and hospital discovery. Preserve these as searchable records. |
| 287 | /হাসপাতাল/ | Hospital and diagnostic-center tiles show doctor counts. Connect each entry to its associated directory results. |
| 9 | /your-doctor/ | The Bengali specialist menu leads here. The page body begins with a specialty directory and counted specialty links. |
| 114 | /doctor-registration/ | Doctor application, plan selection, private review contact and optional account. Moderation and billing need independent authorization. |
| 19 | /services/ | Services layout includes theme filler. Retain an editable services section and review each proposed service before publication. |
| 32 | /blog/ | The public page body is empty and the posts collection returned zero published posts. Preserve the blog destination. |
| 12 | /contact/ | Source body reports a missing contact form and shows theme contact details. The replacement needs a working contact submission and owner-supplied business details. |
| 17 | /faq/ | Bengali help introduction followed by clinic-theme answers and a placeholder emergency contact. Publish answers about actual platform behavior. |
| 15 | /appointments/ | Contact Form 7 enquiry asks for contact details, reason and message. The source describes an office reply. On doctor profiles, a separate chamber-based booking form is visible. |
| 176 | /general-pediatrics/ | English body discusses a private cleanse consultation. Editorial review is needed before promoting pediatric service claims. |
| 21 | /insurances-accepted/ | Body describes forms for new students. No reliable insurer acceptance list was established. |
| 7 | /home/ | Older English pediatric theme homepage with well-baby, allergy and appointment promotions. |
| 275 | /shop/ | WooCommerce shop destination. REST body is empty. |
| 276 | /cart/ | Empty-cart copy and Standard/Pro products. Source amounts use the dollar sign. |
| 277 | /checkout/ | WooCommerce checkout shell. The snapshot cannot verify settlement, gateway or currency configuration. |
| 278 | /my-account/ | WooCommerce account destination. Private account history requires an authorized export. |

## Directory and profile records

| Public resource | Count |
|---|---:|
| Doctors | 9 |
| Specialty terms | 18 |
| Hospital terms | 20 |
| Hierarchical location terms | 29 |
| Designation terms | 4 |
| Search tags | 14 |
| Referenced media files | 10 |

The nine profile pages provided ten chambers and forty-seven weekly schedule rows. Displayed field coverage varies. Nine show degrees, six an experience value, six a parseable consultation fee, eight a designation, six languages, two explicit consultation types and eight a list of services. One doctor has two specialty assignments. Empty fields require owner review. The snapshot retains original WordPress IDs and slugs, including shortened Bengali slugs. [Source records](../migration/source/public.json) · [Extracted profile fields and schedules](../migration/source/profiles.json)

## Visual and interaction evidence

| Surface | Observations from supplied captures |
|---|---|
| Header and footer | Mint header, branded wordmark and compact menu above a promotional registration banner. Footer has Bengali directory copy, quick links, copyright and theme attribution. The supplied footer repeats a link group. |
| Search and results | Rounded search, counted tag pills, location cascade, specialty, hospital, designation, availability and fee controls. Apply/reset, sort, grid/list, columns and pagination are visible. Photo cards show professional details, fees and profile/appointment actions. The rightmost column clips in the supplied homepage capture. |
| Homepage sections | Teal specialty band with white cards, a hospital section and a separate set of specialty tiles. A theme promotional baby-visit CTA and raw slider shortcode follow the directory. The CTA phone is unsuitable as a real contact. |
| Doctor detail | Breadcrumb, portrait, qualifications, experience, views, biography, structured details, services, chambers, schedules, contact and appointment actions. The reference profile also shows reviews, FAQ, map area, claim/update, share, support and a booking form with visit type, date and time. A five-star display alongside zero reviews and verification ticks beside an unverified disclaimer require reconciliation. |
| Doctor registration | Bengali warning, professional identity, consultation types, contact data, fee, portrait, chamber schedule, services and tags, plans, private review contact, optional account, arithmetic challenge and consent. The warning calls for the doctor to register personally while the consent text includes an authorized representative. Confirm representation policy with the owner before publishing legal wording. |
| Responsive behavior | Captures show stacked fields, compact header and multi-column tiles. They do not establish original desktop breakpoints, touch behavior or keyboard behavior. Test the rebuilt pages separately at actual viewport widths. |

The public evidence establishes which controls were displayed. It does not establish successful original appointment confirmation, current clinical verification, delivery of private notifications, subscription activation, actual settlement, retention of review documents or permission rules. Review those records and settings separately before production cutover.
