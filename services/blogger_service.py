from __future__ import annotations

from googleapiclient.errors import HttpError


class BloggerService:
    def __init__(self, api):
        self.api = api

    def list_accessible_blogs(self) -> list[dict]:
        response = self.api.blogs().listByUser(userId="self", view="AUTHOR").execute()
        return response.get("items", []) or []

    def get_post(self, blog_id: str, post_id: str) -> dict | None:
        if not post_id:
            return None
        try:
            return self.api.posts().get(blogId=blog_id, postId=post_id, view="AUTHOR").execute()
        except HttpError as exc:
            if getattr(exc.resp, "status", None) == 404:
                return None
            raise

    def upsert(self, blog_id: str, post_id: str, title: str, content: str, mode: str) -> dict:
        existing = self.get_post(blog_id, post_id)
        body = {"kind": "blogger#post", "title": title, "content": content}
        if existing:
            post = self.api.posts().update(blogId=blog_id, postId=post_id, body=body).execute()
            if mode == "publish" and post.get("status") != "LIVE":
                post = self.api.posts().publish(blogId=blog_id, postId=post_id).execute()
            return post
        return self.api.posts().insert(blogId=blog_id, body=body, isDraft=(mode == "draft")).execute()
