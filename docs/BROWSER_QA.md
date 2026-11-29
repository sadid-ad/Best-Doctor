# Browser verification

On 26 November 2026, headless Chrome 158 on Windows rendered the local Django development site with six published reference listings. Checks used Chromium device emulation and the rendered DOM.

| Viewport | Directory layout | Navigation | Routes checked |
|---|---|---|---|
| 1440 × 900 | Three columns | Desktop links visible | 9 |
| 768 × 1024 | Two columns | Collapsible menu opened and closed | 9 |
| 390 × 844 | One column | Collapsible menu opened and closed | 9 |

The 27 page visits covered the homepage, Hasna Hosen Akhi’s doctor profile, doctor registration, hospitals, specialties, services, FAQ, contact and sign-in. Each rendered its expected heading. Document width stayed within the viewport on every visit. The browser reported zero uncaught JavaScript exceptions. Each checked image that completed loading had positive natural width.

Visual inspection of screenshots from the desktop homepage and mobile registration page confirmed legible Bengali text, branding and banner placement, visible navigation and form controls that fit the viewport. The reference fixture supplied no tags for the homepage chip list during this pass.

## Interaction results

- The grid/list control changed the visible card layout and switched back at all three widths.
- Registration’s optional account checkbox revealed the account fields and enabled input at all three widths.
- A Bengali search for হাসনা returned one profile. An unmatched search displayed the empty-results message.
- Selecting ঢাকা division loaded ঢাকা district, and selecting that district loaded মিরপুর as an available location.

## Scope

These checks cover Chromium rendering, DOM geometry and the listed interactions. Production email delivery, gateway processing, clinical review and assistive-technology testing require separate validation. The initial pass also found generic home-page document titles on several public routes, which was reported for correction.
