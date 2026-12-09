# Facebook Group Distribution — safe operating model

## What this workflow does
- Reads the configured group directory in `data/facebook_groups_directory.csv`.
- Selects up to 8 relevant groups per day, respecting each group's minimum posting gap.
- Uses the latest already-published Facebook Page copy as the source.
- Produces a distinct group-appropriate draft and a manual posting checklist.
- Uploads the daily queue as a GitHub Actions artifact.

## What it deliberately does not do
It does not log into Facebook, automate browser clicks, submit posts, scrape private group content, or bypass group rules. Meta deprecated the Groups API and `publish_to_groups` permission; automated group publishing is not a supported route. Final publication remains a human action inside each group.

## Configure the directory
The first workflow run automatically creates a `FacebookGroups` tab in the existing Google spreadsheet and seeds 100 numbered slots. Maintain the directory there; `data/facebook_groups_directory.csv` is only a backup template. Fill the 100 rows in the `FacebookGroups` tab:
- `group_name`, `group_url`: exact public group name and URL.
- `area`: e.g. الجيزة، الهرم، فيصل، القاهرة.
- `category`: choose `legal`, `local`, `business`, `employment`, or `general`.
- `topic_tags`: comma-separated subjects allowed/relevant to the group.
- `rules`: short summary of group rules; never paste member data.
- `allow_external_links`: YES/NO according to group rules.
- `post_as`: PROFILE or PAGE according to the group's membership/posting rules.
- `priority`: 1 (highest) to 10.
- `min_gap_days`: minimum days before posting again in the same group.
- `last_posted_at`: update after a real post is published.
- `active`: YES only after checking the group rules and confirming it is suitable.

Do not add groups that prohibit professional/legal educational content or self-promotion if the planned content would violate their rules. Avoid collecting group member names or personal details.

## Daily operation
The scheduled workflow runs at 10:00 AM Cairo time, reads the `FacebookGroups` tab, and selects at most 8 groups. It creates:
- `daily_queue.csv`: group URL, tailored copy, link decision, and posting checklist.
- `daily_queue.md`: readable run summary.

Open the artifact, review each group's rules, post manually, then update `last_posted_at` in the directory only after successful publication. The next run will respect the cooldown.

## Recommended rollout
Start with 10–15 groups, observe acceptance and meaningful comments for two weeks, then expand to 30, 60, and finally 100. Keep a daily cap; 100 is the directory size, not the daily blast size.
