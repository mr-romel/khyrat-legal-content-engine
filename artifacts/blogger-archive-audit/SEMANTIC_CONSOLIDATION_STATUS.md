# Semantic Blogger Consolidation — Execution Status

Date: 2026-12-20.

## Full-corpus audit

The full live corpus was exported read-only from Blogger. This pass does not rely on the previous title-similarity clusters alone.

- Live Blogger posts scanned: 524.
- Posts assigned to semantic intent families: 477.
- Semantic intent families identified: 38.
- Candidate merge families marked same/related intent: 32 (463 posts).
- Provisional old-URL to canonical redirect candidates: 431.
- Posts kept in singleton review: 47.
- Six additional families are marked for intent review, split-by-intent, or keep-separate rather than automatic consolidation.

This is a candidate classification based on titles, labels, and the existing source audit. The 32 merge families still require detailed body/FAQ review and legal verification before any old URL is redirected. The generated merged drafts are editorial working material, not publish-ready copy. The 47 singleton posts are not assumed to be unique forever; they need a second semantic pass where their subject overlaps with other topics.

## Key same-intent families found across different titles

- Heritage property development and Ministry of Housing approvals: 57 posts.
- Employee termination: 32 preventive decision-safeguard posts and 60 post-decision invalidity/challenge posts, separated by search intent.
- Negative administrative decision / refusal to act: 69 posts.
- Criminal interrogation: 41 posts.
- Privacy offence / penalties: 61 posts; pre-publication checklist: 15 posts.
- Electronic extortion: 12 posts.
- Fingerprint evidence: 18 posts.
- Harassment: 11 posts.
- Jurisdictional competence: 12 posts.
- Temporary taking of property for public benefit: 9 posts.
- Direct criminal complaint: 4 posts.
- Contract review before signature: 4 posts.
- Coercion as a criminal-law defence: 10 posts.
- Additional families include administrative deadlines, administrative grievances, administrative investigations, disciplinary sanctions, public appointment, employment dispute checklists, payment-card fraud, electronic wallets, sports publishing/IP, kindergarten camera requirements, and customs/import rules.

## Search intent separation

The classification explicitly keeps separate:
- Preventive guidance before an employee-termination decision vs. challenging a decision after issuance.
- The privacy offence and its penalties vs. a practical pre-publication checklist.
- Electronic extortion vs. unauthorized payment-card transactions vs. electronic-wallet compromise.
- Administrative refusal/negative decision vs. procedural deadlines for annulment actions.
- General public appointment vs. other employment rights and labour procedures.

Some categories remain marked for manual intent review rather than being merged automatically.

## Current artifacts

- `full_live_corpus.json`: all 524 live posts, including posts outside previous similarity clusters.
- `full_semantic_intent_map.json`: complete 524-post map, 38 candidate families, and singleton review list.
- `full_semantic_redirect_candidates.csv`: 431 provisional old-URL to canonical-URL candidates. Not applied.
- `full_semantic_merged_drafts.json`: 32 working drafts covering 463 posts; not published.
- `semantic_consolidation_plan.json`: earlier 258-post first-pass plan; superseded by the full-corpus map.
- `semantic_merged_article_drafts.json`: first-pass editorial drafts for the earlier 258-post subset; not a complete final set.
- `SEMANTIC_CONSOLIDATION_STATUS.md`: this execution record.

## Search Console evidence

The connected Search Console data read is limited to the last 30 days on the current plan. The available page-performance extract returned 10 rows and zero clicks, so it is insufficient to select all canonical URLs by historical clicks/impressions.

Index inspection of all 32 current provisional merge-family canonical candidates found:
- 6 submitted and indexed.
- 5 crawled but currently not indexed.
- 6 discovered but currently not indexed.
- 15 unknown to Google.

Canonical selection therefore remains provisional. It must be checked against historical page/query performance and URL history before redirecting.

## Blogger access and redirect readiness

- Saved Blogger browser session opened the exact blog dashboard successfully in read-only mode.
- Blogger API write access passed a temporary draft create/read/delete test.
- The Blogger custom redirect editor was inspected read-only. It exposes source and destination fields and a permanent redirect toggle.
- No live post content, title, labels, status, or redirect setting has been changed by this consolidation work.

## Related legal-source pipeline repair

The separate legal-source retrieval blocker was also repaired. Scanned Arabic PDFs now use a bounded Tesseract Arabic OCR fallback when embedded text extraction contains no Arabic glyphs.

The live no-publishing source check now passes:
- Public appointment / Civil Service Law topic: 4 topic-matched public-source records verified.
- Negative administrative decision / refusal-to-act topic: 1 topic-matched public-source record verified from the Ministry of Finance-hosted Council of State Law 47/1972 PDF.
- The live source verification workflow completed successfully.
- The full repository Quality Check completed successfully after the OCR fallback change.

This repairs source retrieval; it does not itself authorize publication of the merged legal drafts.

## Safe live migration order

1. Review body content, headings, FAQs, and search intent for each of the 29 candidate merge families.
2. Refine the merged article content and check legal citations, statutes, article numbers, and deadlines.
3. Confirm canonical URLs using Search Console evidence and URL history.
4. Back up all affected live posts.
5. Add the required permanent redirects in Blogger and verify the redirect responses.
6. Update the selected canonical posts with the merged content, title, labels, description, and internal links.
7. Move only successfully redirected source posts to Draft; do not delete them or their backups.
8. Reinspect indexing and monitor page/query overlap after Google recrawls.

No live article has been merged or moved to Draft yet. This avoids losing old URLs before their 301 redirects are confirmed and avoids publishing unreviewed legal text.
