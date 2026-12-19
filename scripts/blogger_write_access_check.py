from __future__ import annotations

import json
import os
import sys
import uuid

from blogger_publisher import DEFAULT_BLOG_URL, blog_id, service


def main() -> int:
    blog_url = os.getenv("BLOGGER_URL", DEFAULT_BLOG_URL).strip()
    svc = service()
    bid = os.getenv("BLOGGER_BLOG_ID", "").strip() or blog_id(svc, blog_url)
    marker = uuid.uuid4().hex[:12]
    title = f"[Khyrat automation permission check {marker}]"
    post_id = ""
    try:
        created = svc.posts().insert(
            blogId=bid,
            isDraft=True,
            body={
                "kind": "blogger#post",
                "title": title,
                "content": "<p>Temporary automated permission check. This draft is deleted immediately.</p>",
            },
        ).execute()
        post_id = str(created.get("id") or "").strip()
        if not post_id:
            raise RuntimeError("Blogger created a test draft but returned no post ID.")
        # Draft posts are only visible through the Blogger API with ADMIN view.
        fetched = svc.posts().get(blogId=bid, postId=post_id, fetchBody=True, view="ADMIN").execute()
        if str(fetched.get("title") or "") != title:
            raise RuntimeError("Blogger write verification failed: test draft could not be read back.")
        svc.posts().delete(blogId=bid, postId=post_id).execute()
        post_id = ""
        print("BLOGGER_API_READ=PASS")
        print("BLOGGER_API_CREATE_DRAFT=PASS")
        print("BLOGGER_API_DELETE_TEST_DRAFT=PASS")
        print("BLOGGER_WRITE_PERMISSION=PASS")
        print(json.dumps({"blog_id_suffix": bid[-6:], "test_draft_created_and_deleted": True}))
        return 0
    except Exception as exc:
        if post_id:
            try:
                svc.posts().delete(blogId=bid, postId=post_id).execute()
                print("CLEANUP=PASS")
            except Exception as cleanup_exc:
                print(f"CLEANUP=FAIL:{type(cleanup_exc).__name__}")
        print(f"BLOGGER_WRITE_PERMISSION=FAIL:{type(exc).__name__}:{exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
