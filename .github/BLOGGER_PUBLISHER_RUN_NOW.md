# Blogger post reconciliation and topic-image repair
Run the current Blogger worker once. Reconcile any post already inserted but not written back to Sheets; repair its image only with a topic-specific, QA-approved scene; never create a duplicate or reuse a generic fallback.
Trigger nonce: 179554404

Revision: 2026-12-04 — retry the oldest eligible Blogger queue item after fixing verification of an already-live public permalink. Never create a duplicate post.