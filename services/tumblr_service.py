from __future__ import annotations

import requests


class TumblrService:
    def __init__(self, consumer_key: str, consumer_secret: str, oauth_token: str, oauth_token_secret: str, session=None, auth_factory=None):
        if not all((consumer_key, consumer_secret, oauth_token, oauth_token_secret)):
            raise RuntimeError("Tumblr credentials are incomplete. Set TUMBLR_CONSUMER_KEY, TUMBLR_CONSUMER_SECRET, TUMBLR_OAUTH_TOKEN, and TUMBLR_OAUTH_TOKEN_SECRET.")
        if auth_factory is None:
            try:
                from requests_oauthlib import OAuth1
            except ImportError as exc:
                raise RuntimeError("Tumblr publishing requires requests-oauthlib. Run: python -m pip install -r requirements.txt") from exc
            auth_factory = OAuth1
        self.auth = auth_factory(consumer_key, client_secret=consumer_secret, resource_owner_key=oauth_token, resource_owner_secret=oauth_token_secret, signature_type="auth_header")
        self.session = session or requests.Session()

    def create(self, blog_identifier: str, title: str, content_html: str, mode: str) -> dict:
        if not blog_identifier:
            raise RuntimeError("Tumblr blog identifier is missing for this client")
        # `/posts` requires Tumblr's newer NPF `content` array. This automation
        # publishes the Google Doc as legacy HTML, so it must use `/post`.
        response = self.session.post(f"https://api.tumblr.com/v2/blog/{blog_identifier}/post", auth=self.auth,
            headers={"User-Agent": "SEO-Blog-Posting-Automation/1.0"},
            data={"type": "text", "title": title, "body": content_html, "state": "published" if mode == "publish" else "draft"}, timeout=60)
        if response.status_code >= 400:
            raise RuntimeError(f"Tumblr API {response.status_code}: {response.text[:300]}")
        payload = response.json().get("response") or {}
        post_id = str(payload.get("id") or "")
        url = str(payload.get("post_url") or "")
        if post_id and not url:
            url = self._post_url(blog_identifier, post_id)
        return {"id": post_id, "url": url, "published": ""}

    def _post_url(self, blog_identifier: str, post_id: str) -> str:
        fallback = f"https://{blog_identifier}/post/{post_id}"
        try:
            response = self.session.get(f"https://api.tumblr.com/v2/blog/{blog_identifier}/posts/{post_id}", auth=self.auth,
                headers={"User-Agent": "SEO-Blog-Posting-Automation/1.0"}, timeout=30)
            if response.status_code >= 400: return fallback
            posts = (response.json().get("response") or {}).get("posts") or []
            return str(posts[0].get("post_url") or fallback) if posts else fallback
        except Exception:
            return fallback
