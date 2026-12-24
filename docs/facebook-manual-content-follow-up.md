# Facebook manual content follow-up

The Facebook Story worker also discovers recently published Page feed items that were posted manually from Facebook.

## Automated behavior

- Polls the Page Feed on the existing 15-minute schedule.
- Ignores unpublished feed objects and objects already tracked by the Content sheet.
- Seeds one queue entry per Story offset: +2h, +6h, +10h after publication.
- Generates branded vertical Story artwork from the post image, or a branded text-only background when no image is exposed by Graph API.
- Schedules one Page-authored opening comment at +20 minutes. It first checks recent comments and skips if the Page has already commented.
- Persists Story and comment IDs/statuses in the `Facebook Story Queue` sheet to avoid duplicates.
- Only discovers recent items from the previous two hours during each poll; no historical Story/comment backfill.

## Required Meta access

The configured Page access token must have the appropriate Page task and permissions:
- `pages_read_engagement` and `pages_read_user_content` to read the Page feed and comments.
- `pages_manage_engagement` to publish the opening comment.
- Existing Story publishing permissions and Page task access for photo Stories.

A missing permission is recorded as BLOCKED; the worker does not bypass Meta access controls.

## Reel limitation

Meta's current Page VideoReels reference documents that reading this edge is not supported. The worker classifies a Reel/video if it is returned in the Page Feed, but cannot guarantee discovery of every manually published Reel through the Graph API. Reels already tracked by the project's Content sheet continue to use the existing Reel ID and publication timestamp.

Official references:
- https://developers.facebook.com/docs/graph-api/reference/page/feed/
- https://developers.facebook.com/docs/graph-api/reference/page/video_reels/
- https://developers.facebook.com/docs/graph-api/reference/object/comments/
