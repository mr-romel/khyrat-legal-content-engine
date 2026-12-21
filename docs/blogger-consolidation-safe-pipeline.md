# Blogger consolidation safe pipeline

This workflow uses the existing \`BLOGGER_OAUTH_JSON\` GitHub Actions secret. It reads live Blogger posts, groups near-duplicate candidates using the existing conservative audit, saves complete Blogger API payloads for candidate posts, and exports a proposed redirect review CSV.

## Safety boundary

The workflow is intentionally read-only. It does not update or delete Blogger posts and does not configure redirects. Similarity clusters are candidates only: each cluster requires legal/editorial review and Search Console review before a consolidated article or redirect can be approved.

Blogger API v3 documents post list/update/delete methods but does not document an API for managing Blogger Settings > Errors and redirects > Custom redirects. Configure permanent redirects in Blogger settings after approving each mapping.

## Outputs

- \`consolidation-plan.json\`: candidate groups and provisional primary URLs.
- \`backups/*.json\`: complete original Blogger post payloads for every candidate member.
- \`redirect-review.csv\`: proposed old-path to primary-path mappings, explicitly marked as not configured.
- \`summary.json\`: machine-readable counts and safety status.

## Trigger

- Weekly schedule.
- Manual workflow dispatch.
- Push to main touching \`.github/BLOGGER_CONSOLIDATION_RUN_NOW.md\`, the script, or this workflow.

The GitHub Actions artifact is retained for 90 days.
