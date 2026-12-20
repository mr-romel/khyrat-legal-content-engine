# Blogger Editorial Consolidation Review

Audit snapshot: 2026-12-20.

- Live posts scanned: 524.
- Similarity clusters: 87.
- Posts included in clusters: 258.
- Provisional redirect candidates: 171.
- Exact-content duplicates: 0 in the exact-body cleanup scan.

## Important status

This is a review map, not an applied redirect list. The `suggested_canonical=YES` row in each cluster is a provisional content-quality candidate. It is not yet a final canonical decision because the cluster still needs:

1. Legal-source review of the combined material, including removal of outdated or contradictory legal claims.
2. Search-intent and per-URL Search Console review where reliable data exists.
3. Confirmation that every old Blogger permalink has a permanent redirect to the selected canonical URL.
4. A verified backup of every original post before changing live content.

No clustered post was deleted, moved to Draft, or rewritten by this audit. The exact-body cleanup workflow only moves a post to Draft after a byte-normalized visible-body equality check, stores the original post JSON, and verifies the resulting Blogger status.

## Full-corpus semantic intent consolidation

A read-only export and semantic review covered all 524 live Blogger posts, including the 266 posts outside the earlier similarity clusters.

- `full_live_corpus.json`: all 524 live posts and their content/metadata.
- `full_semantic_intent_map.json`: 38 candidate families covering 477 posts, plus 47 singleton posts for separate review.
- `full_semantic_merged_drafts.json`: 32 merged editorial working drafts covering 463 posts.
- `full_semantic_redirect_candidates.csv`: 431 provisional old-URL to canonical-URL candidates. Not applied.
- `semantic_canonical_index_status.csv`: Search Console URL-inspection status for the 29 provisional canonical candidates.
- `SEMANTIC_CONSOLIDATION_STATUS.md`: current execution state and safe migration order.

The 29 merge families distinguish search intent, including preventive employee-termination guidance vs. challenges to issued decisions, privacy offence vs. pre-publication checklists, and administrative refusal vs. annulment deadlines.

The merged drafts are not published. Legal citations and deadlines require review, canonical URLs remain provisional, and redirects must be installed and verified before source posts are moved to Draft.

## Files

- `similarity_clusters.csv`: all 258 posts with the provisional canonical row marked YES.
- `similarity_pairs.csv`: pair-level title/body similarity evidence.
- `editorial_consolidation_source.json`: full source material for editorial/legal review.
- `provisional_redirect_candidates.csv`: 171 candidate old-URL to canonical-URL mappings. Every row is explicitly marked `PROVISIONAL_REVIEW_REQUIRED`.

Do not upload or apply `provisional_redirect_candidates.csv` as Blogger custom redirects until the legal and canonical review is complete.
