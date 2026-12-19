from __future__ import annotations

import html
import re

import requests


class DevToService:
    base_url = "https://dev.to/api/articles"

    def __init__(self, api_key: str, session=None):
        if not api_key:
            raise RuntimeError("DEVTO_API_KEY is missing from .env")
        self.api_key, self.session = api_key, session or requests.Session()

    def create(self, title: str, content_html: str, mode: str) -> dict:
        payload = {"article": {"title": title, "body_markdown": self._markdown(content_html), "published": mode == "publish"}}
        response = self.session.post(self.base_url, headers={"api-key": self.api_key, "Content-Type": "application/json"}, json=payload, timeout=60)
        if response.status_code >= 400:
            raise RuntimeError(f"Dev.to API {response.status_code}: {response.text[:300]}")
        item = response.json()
        return {"id": str(item.get("id") or ""), "url": str(item.get("url") or ""), "published": str(item.get("published_at") or "")}

    def account_label(self) -> str:
        response = self.session.get("https://dev.to/api/users/me", headers={"api-key": self.api_key}, timeout=30)
        if response.status_code >= 400:
            raise RuntimeError(f"Dev.to account lookup failed: HTTP {response.status_code}")
        user = response.json()
        return str(user.get("username") or user.get("name") or "configured account")

    @staticmethod
    def _markdown(value: str) -> str:
        text = str(value)
        text = re.sub(r"<h([1-3])>(.*?)</h\1>", lambda m: "#" * int(m.group(1)) + " " + html.unescape(re.sub(r"<.*?>", "", m.group(2))) + "\n\n", text, flags=re.S)
        text = re.sub(r"<li>(.*?)</li>", lambda m: "- " + html.unescape(re.sub(r"<.*?>", "", m.group(1))) + "\n", text, flags=re.S)
        text = re.sub(r"</?(?:ul|ol)>", "\n", text)
        text = re.sub(r"<p>(.*?)</p>", lambda m: html.unescape(re.sub(r"<.*?>", "", m.group(1))).strip() + "\n\n", text, flags=re.S)
        return re.sub(r"\n{3,}", "\n\n", re.sub(r"<.*?>", "", text)).strip()
