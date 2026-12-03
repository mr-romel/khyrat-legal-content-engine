# ASO readiness — Khyrat Marketplace Android

Status: INTERNAL / NOT READY FOR STORE SUBMISSION

ASO is a separate workstream from website SEO and social GEO/AEO. Do not publish,
announce, or optimize a public Play Store/App Store listing as if the current
Android package were a production consumer app.

## Verified repository state
- Android application ID: `com.khyrat.marketplace`
- Display label: `خيرت Marketplace`
- Current app opens a configurable WebView dashboard.
- The default URL in `MainActivity.kt` is the Android emulator host
  `http://10.0.2.2:8766/mobile/`; this is not a public production endpoint.
- The manifest currently permits cleartext traffic.
- The repository workflow builds and uploads a debug APK, not a signed release bundle.

## Required before public ASO
1. Confirm the app's actual audience, core user journeys and publicly supported features.
2. Configure a stable HTTPS production endpoint and remove emulator/local defaults.
3. Review WebView security, navigation allowlists, file access, mixed content and cleartext policy.
4. Add production app icon, feature graphic, phone/tablet screenshots and localized store assets.
5. Publish a public privacy policy and complete accurate Data Safety / App Privacy disclosures.
6. Prepare store-specific title, short description/subtitle, full description and keyword set from verified features only.
7. Build and sign a release AAB, verify package identity, versioning and crash-free installation.
8. Complete store policy, legal-service claims, support contact and account ownership review.
9. Submit only after the owner approves the final listing and release artifact.

## Metadata rules
- Use `visibility_standards.build_aso_listing` to validate supplied listing copy.
- The helper returns `DRAFT_ONLY`; it does not submit or publish store metadata.
- Do not add unimplemented features, guaranteed outcomes, fabricated ratings,
  keyword stuffing, competitor brand names or unsupported legal-service claims.
- Measure store impressions, product-page views, install conversion, acquisition
  source, uninstall/retention and qualified downstream enquiries after release.
