from __future__ import annotations

import atexit
import hashlib
import json
import os
import random
import re
import subprocess
import time
import uuid
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlparse

import requests


class SubstackError(RuntimeError): pass
class SubstackAuthenticationError(SubstackError): pass


class _SubstackDocumentParser(HTMLParser):
    """Convert safe blog HTML into the ProseMirror document accepted by Substack's editor."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.content, self.current, self.list_stack, self.marks = [], None, [], []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in {"p", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._flush_current()
            self.current = {"type": "heading", "attrs": {"level": int(tag[1])}, "content": []} if tag.startswith("h") else {"type": "paragraph", "content": []}
        elif tag in {"ul", "ol"}:
            self._flush_current(); self.list_stack.append({"type": "bullet_list" if tag == "ul" else "ordered_list", "content": []})
        elif tag == "li":
            self._flush_current(); self.current = {"type": "paragraph", "content": []}
        elif tag in {"strong", "b"}: self.marks.append({"type": "strong"})
        elif tag in {"em", "i"}: self.marks.append({"type": "em"})
        elif tag == "a" and attributes.get("href"): self.marks.append({"type": "link", "attrs": {"href": attributes["href"]}})
        elif tag == "br": self._add_node({"type": "hard_break"})

    def handle_endtag(self, tag):
        if tag in {"p", "h1", "h2", "h3", "h4", "h5", "h6"}: self._flush_current()
        elif tag == "li":
            paragraph = self._take_current()
            if paragraph and self.list_stack: self.list_stack[-1]["content"].append({"type": "list_item", "content": [paragraph]})
        elif tag in {"ul", "ol"}:
            self._flush_current()
            if self.list_stack:
                listing = self.list_stack.pop()
                if listing["content"]: self.content.append(listing)
        elif tag in {"strong", "b", "em", "i", "a"}:
            if self.marks: self.marks.pop()

    def handle_data(self, data):
        value = data.strip()
        if value: self._add_node({"type": "text", "text": value, **({"marks": list(self.marks)} if self.marks else {})})

    def _add_node(self, node):
        if self.current is None: self.current = {"type": "paragraph", "content": []}
        self.current["content"].append(node)

    def _take_current(self):
        current, self.current = self.current, None
        return current if current and current.get("content") else None

    def _flush_current(self):
        current = self._take_current()
        if current: self.content.append(current)

    def document(self):
        self._flush_current()
        while self.list_stack:
            listing = self.list_stack.pop()
            if listing["content"]: self.content.append(listing)
        if not self.content: raise SubstackError("Substack article conversion produced no content")
        return {"type": "doc", "attrs": {"schemaVersion": "v1", "title": None}, "content": self.content}


@dataclass
class SubstackBrowserResponse:
    status_code: int
    payload: object
    headers: dict
    text: str

    def json(self):
        if not isinstance(self.payload, (dict, list)):
            raise SubstackError("Substack returned a non-JSON response")
        return self.payload


@dataclass
class SubstackResult:
    success: bool
    status: str
    draft_id: str = ""
    post_id: str = ""
    url: str = ""
    published_at: str = ""
    error: str = ""


class SubstackPublisher:
    """Fail-closed publisher using saved state or a user-owned Chrome CDP session."""
    profile_url = "https://substack.com/api/v1/user/profile/self"
    drafts_url = "https://substack.com/api/v1/drafts"
    AUTHENTICATED, NOT_AUTHENTICATED, UNKNOWN = "authenticated", "not_authenticated", "unknown"

    def __init__(self, settings, input_fn=input, output_fn=print, session=None, sleep_fn=time.sleep):
        self.settings, self.input_fn, self.output_fn = settings, input_fn, output_fn
        self.session, self.sleep_fn = session, sleep_fn
        self.playwright = self.browser = self.context = None
        self._attached_to_user_chrome = False
        self._uses_browser_page_session = False
        self._dedicated_chrome_process = None
        self.publication = ""
        self.draft_bylines = []
        atexit.register(self.shutdown)

    def account_label(self):
        return self.publication or self.settings.substack_publication_subdomain or "not configured"

    @staticmethod
    def saved_account_label(settings):
        try:
            state = json.loads(settings.substack_state_file.read_text(encoding="utf-8"))
            return str(state.get("publication") or "").strip() or "saved session"
        except (OSError, ValueError):
            return "saved session" if settings.substack_auth_state_path.is_file() else "not configured"

    def ensure_authenticated(self, force_login=False):
        """Prefer saved state; otherwise obtain it from a normal Chrome browser through CDP."""
        if self.context is not None and not force_login:
            status = self.validate_session()
            if status == self.AUTHENTICATED:
                self._discover_publication()
                return
            self.close()
            if status == self.UNKNOWN:
                self._auth_log("Current session could not be verified; manual reauthentication is required.")
        if not force_login and self.settings.substack_auth_state_path.is_file():
            self._auth_log("Checking saved authentication state...")
            try:
                self._open_saved_state_context()
            except SubstackAuthenticationError:
                self._auth_log("Saved state is invalid; using existing Chrome authentication.")
                self._discard_saved_state()
            else:
                status = self.validate_session()
                if status == self.AUTHENTICATED:
                    self._auth_log("Saved session is valid.")
                    self._discover_publication()
                    return
                self.close()
                if status == self.UNKNOWN:
                    self._auth_log("Saved session could not be verified; manual reauthentication is required.")
                self._auth_log("Saved session is invalid or expired.")
        self._authenticate_using_existing_chrome(force_manual=force_login)

    def _authenticate_using_existing_chrome(self, force_manual=False):
        if self.settings.substack_auth_mode == "dedicated_chrome":
            self._launch_dedicated_chrome()
            self._auth_log("Manual authentication required.")
            self.output_fn("\nSubstack authentication is required.\n\nA dedicated Google Chrome window was opened for Substack.\nPlease log in manually in that window. Complete any OTP, CAPTCHA, verification, or security challenge yourself.\nAfter successful login, return to this terminal and press ENTER.")
            self.input_fn("Press ENTER after successful Substack login: ")
            self._auth_log("Connecting to the dedicated Chrome window...")
            self._connect_existing_chrome()
            if self.find_substack_page() is None:
                raise SubstackAuthenticationError("No Substack tab was found in the dedicated Chrome window")
            status = self.validate_session()
            if status != self.AUTHENTICATED:
                raise SubstackAuthenticationError("Substack authentication was not completed" if status == self.NOT_AUTHENTICATED else "Could not verify Substack authentication")
            self._discover_publication()
            self._save_auth_state()
            self._auth_log("Authentication successful; authentication state saved.")
            return
        self._auth_log("Connecting to existing Chrome...")
        self._connect_existing_chrome()
        if self.find_substack_page() is None:
            self._open_substack_page()
            self._auth_log("No Substack tab found; opened a Substack page in the connected Chrome.")
        if not draft_id:
            self._auth_log("Substack tab detected.")
        status = self.validate_session()
        if status == self.NOT_AUTHENTICATED or force_manual:
            self._auth_log("Manual authentication required.")
            self.output_fn("\nSubstack authentication is required.\n\nPlease log in manually in the currently connected Chrome browser.\nComplete any OTP, CAPTCHA, verification, or security challenge yourself.\nAfter successful login, return to this terminal and press ENTER.")
            self.input_fn("Press ENTER after successful Substack login: ")
            self._auth_log("Validating manual authentication...")
            status = self.validate_session()
        if status != self.AUTHENTICATED:
            raise SubstackAuthenticationError("Substack authentication was not completed" if status == self.NOT_AUTHENTICATED else "Could not verify Substack authentication")
        self._discover_publication()
        self._save_auth_state()
        self._auth_log("Authentication successful; authentication state saved.")

    def _launch_dedicated_chrome(self):
        """Open a separate real Chrome profile without attaching Playwright until the user confirms login."""
        chrome = self._find_chrome_executable()
        port = urlparse(self.settings.substack_cdp_url).port
        if port is None:
            raise SubstackAuthenticationError("SUBSTACK_CDP_URL must include a remote-debugging port")
        profile = self.settings.substack_chrome_profile_path
        profile.mkdir(parents=True, exist_ok=True)
        destination = f"https://{self.settings.substack_publication_subdomain}.substack.com" if self.settings.substack_publication_subdomain else "https://substack.com"
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            self._dedicated_chrome_process = subprocess.Popen(
                [str(chrome), f"--remote-debugging-port={port}", f"--user-data-dir={profile}", destination],
                creationflags=flags,
            )
        except OSError as exc:
            raise SubstackAuthenticationError("Could not open the dedicated Google Chrome window") from exc
        self._auth_log("Dedicated Chrome window opened. The application will not close it.")

    def _find_chrome_executable(self):
        configured = self.settings.substack_chrome_executable.strip()
        candidates = [configured] if configured else []
        candidates.extend([
            os.path.join(os.environ.get("PROGRAMFILES", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
        ])
        for candidate in candidates:
            if candidate and os.path.isfile(candidate): return candidate
        raise SubstackAuthenticationError("Google Chrome was not found. Set SUBSTACK_CHROME_EXECUTABLE to chrome.exe in .env")

    def _connect_existing_chrome(self):
        self._start_playwright()
        try:
            self.browser = self.playwright.chromium.connect_over_cdp(self.settings.substack_cdp_url)
        except Exception as exc:
            self._stop_playwright_only()
            raise SubstackAuthenticationError("Could not connect to the existing Chrome browser. Please start Chrome with remote debugging enabled at " + self.settings.substack_cdp_url + " and try again.") from exc
        self._attached_to_user_chrome = True
        self._uses_browser_page_session = True
        if not self.browser.contexts:
            self.close()
            raise SubstackAuthenticationError("Existing Chrome has no accessible browser context")
        self.context = self.browser.contexts[0]

    def find_substack_page(self):
        """Return an existing Substack tab from any CDP context, preferring the configured publication."""
        matches = []
        for context in self.browser.contexts if self.browser else []:
            for page in context.pages:
                hostname = urlparse(page.url).hostname or ""
                if hostname == "substack.com" or hostname.endswith(".substack.com"):
                    matches.append(page)
        desired = self.settings.substack_publication_subdomain.casefold()
        if desired:
            return next((page for page in matches if urlparse(page.url).hostname == f"{desired}.substack.com"), None) or next((page for page in matches if urlparse(page.url).hostname == "substack.com"), None)
        return next((page for page in matches if urlparse(page.url).hostname == "substack.com"), None) or (matches[0] if matches else None)

    def _open_substack_page(self):
        if self.context is None: raise SubstackAuthenticationError("No Chrome context is available for Substack login")
        page = self.context.new_page()
        destination = f"https://{self.settings.substack_publication_subdomain}.substack.com" if self.settings.substack_publication_subdomain else "https://substack.com"
        try:
            page.goto(destination, wait_until="domcontentloaded")
        except Exception as exc:
            raise SubstackAuthenticationError("Could not open Substack in the connected Chrome browser") from exc
        return page

    def _open_saved_state_context(self):
        self._start_playwright()
        try:
            self.browser = self.playwright.chromium.launch(headless=self.settings.substack_headless)
            self.context = self.browser.new_context(storage_state=str(self.settings.substack_auth_state_path))
            destination = f"https://{self.settings.substack_publication_subdomain}.substack.com" if self.settings.substack_publication_subdomain else "https://substack.com"
            self.context.new_page().goto(destination, wait_until="domcontentloaded")
            self._uses_browser_page_session = True
        except Exception as exc:
            self.close()
            raise SubstackAuthenticationError("Saved Substack authentication state is unreadable") from exc

    def validate_session(self):
        """Return authenticated, not_authenticated, or unknown. Network failures are not logout."""
        try:
            self._request("GET", self.profile_url, retry=False)
            return self.AUTHENTICATED
        except SubstackAuthenticationError:
            return self.NOT_AUTHENTICATED
        except SubstackError as exc:
            self._auth_log(f"Session endpoint could not verify authentication: {self._safe_error_summary(exc)}")
            if self._uses_browser_page_session and self._has_logged_in_ui_indicator():
                self._auth_log("Authenticated Substack browser interface detected.")
                return self.AUTHENTICATED
            return self.UNKNOWN

    def _has_logged_in_ui_indicator(self):
        page = self.find_substack_page()
        if page is None: return False
        try:
            text = page.locator("body").inner_text(timeout=5000).casefold()
        except Exception:
            return False
        signed_out = "log in or sign up" in text or "sign in to substack" in text
        return not signed_out and "what's on your mind?" in text

    @staticmethod
    def _safe_error_summary(error):
        message = str(error)
        status = re.search(r"HTTP\s+(\d{3})", message)
        return f"HTTP {status.group(1)}" if status else "temporary endpoint error"

    def _save_auth_state(self):
        if self.context is None: raise SubstackAuthenticationError("No authenticated Chrome context is available to save")
        self.settings.substack_auth_state_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.context.storage_state(path=str(self.settings.substack_auth_state_path))
        except Exception as exc:
            raise SubstackAuthenticationError("Authenticated Substack state could not be saved") from exc

    def _discard_saved_state(self):
        try: self.settings.substack_auth_state_path.unlink(missing_ok=True)
        except OSError as exc: raise SubstackAuthenticationError("Invalid saved Substack state could not be removed") from exc

    def publish(self, title, html, source_document_id, mode):
        operation = uuid.uuid4().hex[:10]
        cleaned = self._validate_and_clean(title, html)
        fingerprint = hashlib.sha256((title.strip() + "\n" + cleaned).encode("utf-8")).hexdigest()
        state = self._load_state(); item = state.get("articles", {}).get(fingerprint, {})
        if item.get("status") == "PUBLISHED": return SubstackResult(True, "published", item.get("draft_id", ""), item.get("post_id", ""), item.get("url", ""), item.get("published_at", ""))
        self._log(operation, "Authentication check"); self.ensure_authenticated()
        draft_id = str(item.get("draft_id") or "")
        if draft_id:
            try:
                draft = self._get_draft(draft_id)
            except SubstackError as exc:
                if "HTTP 404" not in str(exc): raise
                self._log(operation, "Saved draft record is stale; creating a replacement draft")
                item["unavailable_draft_id"] = draft_id
                item.pop("draft_id", None)
                self._save_state(state)
                draft_id = ""
            if draft_id:
                if self._is_published(draft): return self._persist_published(state, fingerprint, draft_id, draft)
                self._log(operation, "Updating recovered draft content")
                draft = self._update_draft(draft_id, title, cleaned)
        if not draft_id:
            self._log(operation, "Creating draft"); draft = self._create_draft(title, cleaned); draft_id = self._id(draft)
            if not draft_id: raise SubstackError("Draft creation did not return a draft ID")
            record = state.setdefault("articles", {}).setdefault(fingerprint, {})
            record.update({"status": "DRAFT_CREATED", "draft_id": draft_id, "source_document_id": source_document_id, "publication": self.publication}); self._save_state(state)
        draft = self._get_draft(draft_id); self._verify_draft(draft, title)
        if mode == "draft": return SubstackResult(True, "draft", draft_id=draft_id, url=self._draft_editor_url(draft_id))
        if self.settings.substack_send_email: self._log(operation, "WARNING: publishing will send Substack email notification")
        self._log(operation, "Publishing verified draft"); published = self._publish_draft(draft_id)
        verified = self._verify_published_result(draft_id, published)
        if not self._is_published(verified): raise SubstackError("Publish verification failed; draft state remains unknown")
        return self._persist_published(state, fingerprint, draft_id, verified)

    def _discover_publication(self):
        profile = self._request("GET", self.profile_url).json()
        publications = self._publication_candidates(profile)
        desired = self.settings.substack_publication_subdomain.casefold()
        if desired: publications = [item for item in publications if str(item.get("subdomain") or item.get("hostname") or "").casefold().removesuffix(".substack.com") == desired]
        if not desired:
            page_publication = self._publication_from_open_page()
            if page_publication:
                matched = [item for item in publications if str(item.get("subdomain") or item.get("hostname") or "").casefold().removesuffix(".substack.com") == page_publication.casefold()]
                publications = matched or [{"subdomain": page_publication}]
        if len(publications) != 1:
            if not publications:
                raise SubstackAuthenticationError("No accessible Substack publication was found. Set SUBSTACK_PUBLICATION_SUBDOMAIN in .env, then sign in again.")
            raise SubstackAuthenticationError("More than one Substack publication is accessible. Set SUBSTACK_PUBLICATION_SUBDOMAIN in .env to the publication subdomain.")
        publication = publications[0]; self.publication = str(publication.get("subdomain") or publication.get("hostname") or publication.get("name") or "").strip()
        if not self.publication: raise SubstackAuthenticationError("Substack publication could not be identified")
        self.draft_bylines = self._draft_bylines_from_profile(profile)
        state = self._load_state(); state["publication"] = self.publication; self._save_state(state)

    @staticmethod
    def _publication_candidates(profile):
        """Read known profile containers without logging profile data or authentication details."""
        if not isinstance(profile, dict): return []
        containers = [profile]
        containers.extend(value for value in (profile.get("user"), profile.get("profile"), profile.get("data")) if isinstance(value, dict))
        candidates = []
        for container in containers:
            for key in ("publications", "publication", "publication_users", "publicationUsers"):
                value = container.get(key, [])
                if isinstance(value, dict): value = [value]
                if not isinstance(value, list): continue
                for item in value:
                    publication = item.get("publication") if isinstance(item, dict) and isinstance(item.get("publication"), dict) else item
                    if isinstance(publication, dict) and (publication.get("subdomain") or publication.get("hostname") or publication.get("name")):
                        candidates.append(publication)
        unique = {}
        for item in candidates:
            key = str(item.get("subdomain") or item.get("hostname") or item.get("name")).casefold()
            unique[key] = item
        return list(unique.values())

    def _publication_from_open_page(self):
        for context in self.browser.contexts if self.browser else []:
            for page in context.pages:
                hostname = (urlparse(page.url).hostname or "").casefold()
                if hostname.endswith(".substack.com") and hostname != "substack.com":
                    return hostname.removesuffix(".substack.com")
        return ""

    def _draft_bylines_from_profile(self, profile):
        """Build the required byline from authenticated profile data without persisting or logging IDs."""
        containers = [profile]
        if isinstance(profile, dict):
            containers.extend(value for value in (profile.get("user"), profile.get("profile"), profile.get("data")) if isinstance(value, dict))
        user_id = next((container.get("id") for container in containers if isinstance(container, dict) and container.get("id") is not None), None)
        target = self.publication.casefold().removesuffix(".substack.com")
        publication_user_id = None
        for container in containers:
            if not isinstance(container, dict): continue
            for key in ("publicationUsers", "publication_users"):
                values = container.get(key, [])
                if isinstance(values, dict): values = [values]
                for value in values if isinstance(values, list) else []:
                    if not isinstance(value, dict): continue
                    publication = value.get("publication") if isinstance(value.get("publication"), dict) else value
                    name = str(publication.get("subdomain") or publication.get("hostname") or "").casefold().removesuffix(".substack.com")
                    if name == target:
                        publication_user_id = value.get("publicationUserId") or value.get("id")
                        break
                if publication_user_id is not None: break
            if publication_user_id is not None: break
        if user_id is None or publication_user_id is None:
            raise SubstackAuthenticationError("Substack author byline could not be identified for this publication")
        return [{"id": user_id, "publicationUserId": publication_user_id, "is_guest": False}]

    def _publication_api_url(self, suffix):
        hostname = self.publication if self.publication.endswith(".substack.com") else f"{self.publication}.substack.com"
        return f"https://{hostname}{suffix}"

    def _draft_editor_url(self, draft_id):
        hostname = self.publication if self.publication.endswith(".substack.com") else f"{self.publication}.substack.com"
        return f"https://{hostname}/publish/post/{draft_id}"

    def _create_draft(self, title, body):
        payload = self._draft_payload(title)
        created = self._request("POST", self._publication_api_url("/api/v1/drafts"), json=payload).json()
        draft_id = self._id(created)
        if not draft_id: raise SubstackError("Draft creation did not return a draft ID")
        return self._update_draft(draft_id, title, body)

    def _draft_payload(self, title, body=None):
        payload = {
            "draft_title": title,
            "draft_subtitle": "",
            "type": "newsletter",
            "audience": "everyone",
            "draft_bylines": self.draft_bylines,
        }
        if body is not None: payload["draft_body"] = json.dumps(self._substack_document(body), ensure_ascii=False)
        return payload

    def _update_draft(self, draft_id, title, body):
        payload = self._draft_payload(title, body)
        updated = self._request("PUT", self._publication_api_url(f"/api/v1/drafts/{draft_id}"), json=payload).json()
        if isinstance(updated, dict) and not self._id(updated): updated["id"] = draft_id
        return updated

    @staticmethod
    def _substack_document(html):
        parser = _SubstackDocumentParser()
        try:
            parser.feed(html); parser.close()
            return parser.document()
        except SubstackError:
            raise
        except Exception as exc:
            raise SubstackError("Could not convert the generated HTML into a Substack article") from exc
    def _get_draft(self, draft_id): return self._request("GET", self._publication_api_url(f"/api/v1/drafts/{draft_id}")).json()
    def _publish_draft(self, draft_id): return self._request("POST", self._publication_api_url(f"/api/v1/drafts/{draft_id}/publish"), json={"send": self.settings.substack_send_email, "share_automatically": False}).json()

    def _verify_published_result(self, draft_id, payload):
        if self._is_published(payload): return payload
        slug = str(payload.get("slug") or "").strip()
        if slug: return self._request("GET", self._publication_api_url(f"/api/v1/posts/{slug}")).json()
        try: return self._get_draft(draft_id)
        except SubstackError as exc: raise SubstackError("Substack publish result did not provide a verifiable post URL") from exc

    def _request(self, method, url, retry=True, **kwargs):
        if self.session is None and self.context is None: raise SubstackAuthenticationError("Substack session is unavailable")
        attempts, last = self.settings.substack_max_retries if retry else 1, None
        for attempt in range(attempts):
            self._delay(self.settings.substack_request_min_delay, self.settings.substack_request_max_delay)
            try:
                if self._uses_browser_page_session:
                    response = self._browser_session_fetch(method, url, kwargs.get("json"))
                elif self.context is not None:
                    response = self.context.request.fetch(url, method=method, timeout=self.settings.substack_api_timeout, data=kwargs.get("json"))
                else:
                    response = self.session.request(method, url, timeout=self.settings.substack_api_timeout, **kwargs)
            except Exception as exc: last = SubstackError(f"Substack network error: {exc}")
            else:
                status = getattr(response, "status_code", getattr(response, "status", 0))
                if status == 401: raise SubstackAuthenticationError("Substack session expired: HTTP 401")
                if status == 403: raise SubstackAuthenticationError("Substack rejected this action: HTTP 403. Confirm this account is an author/admin of the configured publication.")
                if status < 400: return response
                if status == 429 or status >= 500:
                    last = SubstackError(f"Substack temporary API error: HTTP {status}")
                    retry_after = getattr(response, "headers", {}).get("Retry-After")
                    if attempt < attempts - 1: self.sleep_fn(float(retry_after) if str(retry_after or "").replace(".", "", 1).isdigit() else 2 ** attempt + random.random()); continue
                else:
                    body = response.text() if callable(getattr(response, "text", None)) else str(getattr(response, "text", "")); raise SubstackError(f"Substack API error: HTTP {status}: {body[:300]}")
            if attempt < attempts - 1: self.sleep_fn(2 ** attempt + random.random())
        raise last or SubstackError("Substack request failed")

    def _browser_session_fetch(self, method, url, body):
        """Use the attached Chrome tab's own cookies; no cookies or headers are exposed to logs."""
        page = self._page_for_request_origin(url)
        if page is None: raise SubstackAuthenticationError("No Substack tab is available for authenticated requests")
        result = page.evaluate(
            """async ({url, method, body}) => {
                const csrfMeta = document.querySelector('meta[name="csrf-token"], meta[name="csrf_token"]')?.content;
                const csrfCookie = document.cookie.match(/(?:^|;\\s*)(?:csrf_token|csrf|xsrf-token)=([^;]+)/i)?.[1];
                const csrf = csrfMeta || (csrfCookie ? decodeURIComponent(csrfCookie) : '');
                const headers = body === null ? {} : {'Content-Type': 'application/json'};
                if (csrf) {
                    headers['X-CSRF-Token'] = csrf;
                    headers['X-XSRF-TOKEN'] = csrf;
                }
                const response = await fetch(url, {method, credentials: 'include', headers, body: body === null ? undefined : JSON.stringify(body)});
                const text = await response.text();
                let payload = null;
                try { payload = JSON.parse(text); } catch (_) {}
                return {status: response.status, payload, headers: Object.fromEntries(response.headers.entries()), text};
            }""",
            {"url": url, "method": method, "body": body},
        )
        return SubstackBrowserResponse(int(result["status"]), result.get("payload"), result.get("headers", {}), result.get("text", ""))

    def _page_for_request_origin(self, url):
        target_host = urlparse(url).hostname or ""
        for context in self.browser.contexts if self.browser else []:
            for page in context.pages:
                if urlparse(page.url).hostname == target_host:
                    return page
        if self.context is None: return None
        try:
            page = self.context.new_page()
            page.goto(f"https://{target_host}", wait_until="domcontentloaded")
            return page
        except Exception as exc:
            raise SubstackError("Could not open the Substack publication for its authenticated request") from exc

    @staticmethod
    def _id(payload): return str(payload.get("id") or payload.get("draft_id") or payload.get("post_id") or "")
    @staticmethod
    def _is_published(payload): return bool(payload.get("is_published") or payload.get("published") or payload.get("publication_date") or payload.get("post_date") or payload.get("slug"))
    def _verify_draft(self, draft, title):
        draft_title = str(draft.get("draft_title") or draft.get("title") or "").strip()
        draft_body = str(draft.get("draft_body") or draft.get("body") or draft.get("body_html") or "").strip()
        if not self._id(draft) or self._is_published(draft) or draft_title != title.strip() or not draft_body: raise SubstackError("Draft verification failed")
    def _persist_published(self, state, fingerprint, draft_id, payload):
        url = str(payload.get("canonical_url") or payload.get("url") or "")
        if not url and payload.get("slug"): url = self._publication_api_url(f"/p/{payload['slug']}")
        if not url: raise SubstackError("Published URL could not be verified")
        item = state.setdefault("articles", {}).setdefault(fingerprint, {}); item.update({"status": "PUBLISHED", "draft_id": draft_id, "post_id": self._id(payload), "url": url, "published_at": str(payload.get("published_at") or payload.get("publication_date") or "")}); self._save_state(state)
        return SubstackResult(True, "published", item["draft_id"], item["post_id"], item["url"], item["published_at"])
    def _validate_and_clean(self, title, html):
        if not title.strip() or len(title) > 200 or re.search(r"[\x00-\x1f]", title): raise SubstackError("Substack title is invalid")
        text = re.sub(r"<script.*?</script>|<iframe.*?</iframe>|\son\w+\s*=\s*(['\"]).*?\1", "", str(html), flags=re.I | re.S); text = re.sub(r"(?i)(href|src)\s*=\s*(['\"])\s*(?:javascript|data):.*?\2", "", text)
        plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()
        if len(plain) < 80 or re.search(r"\b(todo|lorem ipsum|insert content|test article|your text here)\b", plain, re.I): raise SubstackError("Substack article validation failed")
        if len(set(plain.casefold().split())) < 8: raise SubstackError("Substack article appears excessively repetitive")
        return text.strip()
    def _load_state(self):
        try: return json.loads(self.settings.substack_state_file.read_text(encoding="utf-8"))
        except FileNotFoundError: return {"articles": {}}
        except ValueError: raise SubstackError("Substack recovery state is invalid")
    def _save_state(self, state):
        self.settings.substack_state_file.parent.mkdir(parents=True, exist_ok=True); temp = self.settings.substack_state_file.with_suffix(".tmp"); temp.write_text(json.dumps(state, indent=2), encoding="utf-8"); temp.replace(self.settings.substack_state_file)
    def _start_playwright(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc: raise SubstackAuthenticationError("Playwright is missing. Run install.bat again.") from exc
        if self.playwright is None: self.playwright = sync_playwright().start()
    def close(self):
        """Close only application-owned browser resources; never close the user's CDP Chrome."""
        if not self._attached_to_user_chrome:
            if self.context is not None: self.context.close()
            if self.browser is not None: self.browser.close()
        self.context = self.browser = None; self._attached_to_user_chrome = False; self._uses_browser_page_session = False; self._stop_playwright_only()

    def shutdown(self):
        """Run only when this terminal exits; terminate only Chrome launched by this application."""
        self.close()
        process = self._dedicated_chrome_process
        if process is None or process.poll() is not None: return
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            self._dedicated_chrome_process = None
    def _stop_playwright_only(self):
        if self.playwright is not None: self.playwright.stop()
        self.playwright = None
    def _delay(self, low, high): self.sleep_fn(random.uniform(low, high))
    def _log(self, operation, message): self.output_fn(f"[SUBSTACK] [operation={operation}] {message}")
    def _auth_log(self, message): self.output_fn(f"[Substack Auth] {message}")
