# Semantic Blogger Consolidation — Execution Status

Date: 2026-12-20

## Scope and method

This is an intent-based editorial consolidation, not a title-similarity cleanup.

- Live Blogger posts scanned in the source audit: 524.
- Similarity clusters in the source audit: 87.
- Posts in those clusters: 258.
- Re-grouped semantic families: 13.
- Provisional old-URL to canonical redirect candidates: 245.
- Consolidated editorial drafts: 13.

The grouping separates different search intents where necessary:
- Public-employee termination before the decision vs. challenging a decision after issuance.
- Privacy-offence/penalties vs. a pre-publication privacy checklist.

Other families combine complementary legal angles into one reference article: heritage property development, criminal interrogation, negative administrative decisions, fingerprint evidence, harassment, jurisdiction, public appointment, general legal preparation, and temporary taking for public benefit.

## Current artifacts

- `semantic_consolidation_plan.json`: family membership, source post IDs, candidate canonical URLs, and source metrics.
- `semantic_merged_article_drafts.json`: 13 intent-led merged editorial drafts with section manifests.
- `semantic_redirect_map.csv`: 245 provisional old URL to candidate canonical URL mappings.
- `provisional_redirect_candidates.csv`: earlier cluster-level redirect candidates.

## Search Console evidence

The connected Search Console data read is limited to the last 30 days on the current plan. The available page-performance extract returned 10 rows and zero clicks, so it is insufficient to choose all canonical URLs by clicks/impressions.

Index inspection of the 13 provisional family canonicals found:
- 2 submitted and indexed.
- 1 crawled but currently not indexed.
- 3 discovered but currently not indexed.
- 7 unknown to Google.

Therefore the current canonical choices are provisional content-quality candidates, not a final performance-based decision. A full URL-level GSC comparison is still required when the relevant historical data is available.

## Live-write safety

- Saved Blogger session opened the exact dashboard successfully in read-only mode.
- Blogger API read/create-draft/delete-test-draft permission check passed.
- No live article content, status, title, label, or redirect setting has been changed by this consolidation work.

## Why live consolidation is still gated

The 245 old URLs must not be moved to Draft or deleted before their permanent redirects are installed and verified. Otherwise, old links may become 404s and lose accumulated signals.

The merged drafts are editorial working drafts assembled from existing source content. They still require legal verification for statutes, article numbers, procedural deadlines, and claims that may conflict across source posts. They must not be published as-is.

## Safe execution order

1. Complete legal review and refine the 13 merged drafts.
2. Confirm final canonical URLs using the available Search Console/index evidence and URL history.
3. Add the 245 required custom 301 redirects in Blogger and verify representative redirects.
4. Back up every source post and update the 13 canonical posts.
5. Move only successfully redirected source posts to Draft; never delete the backups.
6. Rebuild internal links, labels, search descriptions, and service/contact CTAs.
7. Reinspect indexing and monitor query/page overlap after Google recrawls.

No mass deletion or draft conversion is authorized by this report.
