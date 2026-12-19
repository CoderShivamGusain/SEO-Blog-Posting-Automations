from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

from services.google_retry import build

from config.settings import Settings
from services.blog_workflow_sheet_service import BlogWorkflowSheetService
from services.blogger_account_service import BloggerAccountService
from services.client_registry_service import ClientRegistryService
from services.client_spreadsheet_service import ClientSpreadsheetService
from services.google_auth_service import GoogleAuthService
from services.google_doc_html_service import GoogleDocHtmlService
from services.master_sheet_service import MasterSheetService
from services.active_client import ActiveClient
from services.devto_service import DevToService
from services.tumblr_service import TumblrService
from services.substack_service import SubstackPublisher

logger = logging.getLogger(__name__)
DOC_URL = re.compile(r"https://docs\.google\.com/document/d/([A-Za-z0-9_-]+)")


@dataclass
class PublishClientResult:
    name: str
    eligible: int = 0
    drafts: int = 0
    published: int = 0
    skipped: int = 0
    failures: list[str] = field(default_factory=list)

    @property
    def state(self):
        if self.failures and self.drafts + self.published: return "partial"
        return "failed" if self.failures else "completed"


@dataclass
class PublishRunSummary:
    results: list[PublishClientResult]

    def __str__(self):
        lines = ["Publishing run finished"]
        for item in self.results:
            lines.extend(["", f"{item.name}: {item.state}", f"  Eligible rows: {item.eligible}",
                          f"  Drafts created/updated: {item.drafts}", f"  Posts published: {item.published}",
                          f"  Rows skipped: {item.skipped}", f"  Row errors: {len(item.failures)}"])
            if item.failures: lines.append(f"  Errors: {'; '.join(item.failures[:3])}")
        return "\n".join(lines)


class BlogPublishingService:
    def __init__(self, master, spreadsheets, sheet, registry, accounts, documents, settings, progress_fn=None):
        self.master, self.spreadsheets, self.sheet = master, spreadsheets, sheet
        self.registry, self.accounts, self.documents = registry, accounts, documents
        self.settings = settings
        self.progress_fn = progress_fn
        self.substack = None

    def _progress(self, message):
        logger.info(message)
        if self.progress_fn: self.progress_fn(f"[{datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}] {message}")

    def list_active_clients(self) -> list[ActiveClient]:
        self.master.validate_access(); self.master.ensure_headers()
        registry = self.registry.load(); active = []
        for row in self.master.read_rows():
            if row.working_status.casefold() not in {"true", "yes", "1"}: continue
            matches = [(key, value) for key, value in registry.items() if str(value.get("projectClient", "")).strip().casefold() == row.project_client.casefold()]
            if len(matches) != 1:
                active.append(ActiveClient("", row.project_client, "", row, {}, "Missing internal client mapping; run Sync clients first"))
            else:
                key, record = matches[0]; active.append(ActiveClient(key, row.project_client, str(record.get("domain", "")), row, record))
        return active

    def choose_account(self, input_fn=input, output_fn=print):
        while True:
            accounts = self.accounts.list_accounts()
            output_fn("\nBlogger accounts")
            for index, item in enumerate(accounts, 1): output_fn(f"{index}. {item['label']}")
            if not accounts:
                output_fn("No Blogger account connected. Connecting your Blogger account now.")
                return self.accounts.connect("Your Blogger account", "your", force=False)
            output_fn("A. Add another Blogger account")
            output_fn("R. Remove an account")
            output_fn("B. Back")
            choice = input_fn("Select an account or action: ").strip()
            if choice.casefold() == "b": return None
            if choice.casefold() == "a":
                label = input_fn("Account label: ").strip()
                if not label: output_fn("Account label is required."); continue
                account_id = None
                existing = next((x for x in accounts if x.get("id") == account_id), None)
                return self.accounts.connect(label, account_id, force=bool(existing))
            if choice.casefold() == "r":
                number = input_fn("Account number to remove: ").strip()
                if number.isdigit() and 1 <= int(number) <= len(accounts): self.accounts.remove(accounts[int(number)-1]["id"]); output_fn("Account removed.")
                else: output_fn("Invalid account number.")
                continue
            if choice.isdigit() and 1 <= int(choice) <= len(accounts): return accounts[int(choice)-1]
            output_fn("Invalid selection.")

    @staticmethod
    def choose_mode(input_fn=input, output_fn=print):
        output_fn("\n1. Create drafts on selected sites")
        output_fn("2. Publish immediately on selected sites (default)")
        output_fn("B. Back")
        choice = input_fn("Select publish mode [2]: ").strip().casefold()
        if choice == "b": return None
        if choice == "":
            confirmation = input_fn("Publish immediately? Type Y to confirm or N to cancel: ").strip().casefold()
            return "publish" if confirmation == "y" else None
        if choice == "1": return "draft"
        if choice == "2":
            confirmation = input_fn("Publish immediately? Type Y to confirm or N to cancel: ").strip().casefold()
            return "publish" if confirmation == "y" else None
        output_fn("Invalid publish mode."); return None

    def run(self, clients, mode, input_fn=input, output_fn=print):
        if self._has_substack_rows(clients):
            self._progress("Substack authentication check started")
            self._substack(input_fn, output_fn).ensure_authenticated()
            self._progress(f"Substack authentication valid | publication={self.substack.account_label()}")
        results = []
        completed_previous_client_post = False
        for client in clients:
            result = PublishClientResult(client.project_client); results.append(result)
            self._progress(f"Client: {client.project_client}")
            try:
                sheet_url = client.row.sheet_url
                sheet_id = self.spreadsheets.require_editable_spreadsheet(sheet_url)["id"]
                self.sheet.ensure_workflow_tab(sheet_id)
                rows = self.sheet.read_publish_rows(sheet_id)
                eligible = [row for row in rows if row.approved_blog.casefold() == "yes" and row.posted.casefold() != "yes" and DOC_URL.search(row.generated_blog) and row.publish_site in {"blogger", "dev.to", "tumblr", "substack"}]
                result.eligible = len(eligible); result.skipped += len(rows) - len(eligible)
                if eligible and completed_previous_client_post:
                    self._progress("Waiting 5 seconds before the next client's post")
                    time.sleep(5)
                completed_previous_client_post = False
                for index, row in enumerate(eligible, 1):
                    self._progress(f"Eligible row {index}/{len(eligible)} | sheet row {row.row_number}")
                    try:
                        document_id = DOC_URL.search(row.generated_blog).group(1)
                        title, content = self.documents.convert(document_id, row.topic)
                        post, publisher_label = self._publish_row(client, row, title, content, document_id, mode, input_fn, output_fn)
                        self._record_publish_result(sheet_id, row, post, publisher_label, mode)
                        if mode == "draft": result.drafts += 1
                        else: result.published += 1
                        self._progress(f"Row {row.row_number}: {'draft saved' if mode == 'draft' else 'published'}; posted link added to sheet")
                        if index < len(eligible):
                            if row.publish_site == "substack":
                                self._progress("Waiting before the next Substack blog")
                                self.substack._delay(self.settings.substack_publish_min_delay, self.settings.substack_publish_max_delay)
                            else:
                                self._progress("Waiting 20 seconds before the next blog")
                                time.sleep(20)
                        else:
                            completed_previous_client_post = True
                    except Exception as exc:
                        result.failures.append(f"row {row.row_number} ({row.topic}): {exc}")
                        self._progress(f"FAILED row {row.row_number}: {exc}; stopping this client's queue")
                        break
            except Exception as exc:
                result.failures.append(str(exc)); self._progress(f"FAILED client {client.project_client}: {exc}")
        return PublishRunSummary(results)

    def preview_eligible_rows(self, clients):
        """Return exact publish-ready row counts before the operator confirms a mode."""
        preview = []
        for client in clients:
            try:
                if client.mapping_error:
                    raise RuntimeError(client.mapping_error)
                sheet_id = self.spreadsheets.require_editable_spreadsheet(client.row.sheet_url)["id"]
                self.sheet.ensure_workflow_tab(sheet_id)
                rows = self.sheet.read_publish_rows(sheet_id)
                counts = {site: 0 for site in ("blogger", "dev.to", "tumblr", "substack")}
                for row in rows:
                    if row.approved_blog.casefold() == "yes" and row.posted.casefold() != "yes" and DOC_URL.search(row.generated_blog) and row.publish_site in counts:
                        counts[row.publish_site] += 1
                preview.append((client.project_client, counts, ""))
            except Exception as exc:
                preview.append((client.project_client, {site: 0 for site in ("blogger", "dev.to", "tumblr", "substack")}, str(exc)))
        return preview

    def publishing_accounts(self, clients):
        """Show the saved/default account that will be used for every destination."""
        accounts = {str(item.get("id")): str(item.get("label")) for item in self.accounts.list_accounts()}
        if self.settings.devto_api_key:
            try: devto = DevToService(self.settings.devto_api_key).account_label()
            except Exception: devto = "configured (unable to verify)"
        else:
            devto = "not configured"
        blogger_accounts, tumblr_accounts = set(), set()
        for client in clients:
            record = self.registry.load().get(client.site_id, {})
            blogger_accounts.add(accounts.get(str(record.get("defaultPublishingAccount") or ""), "not configured"))
            tumblr_accounts.add(str(record.get("tumblrBlogIdentifier") or "").strip() or "not configured")
        return {
            "blogger": ", ".join(sorted(blogger_accounts)) or "not configured",
            "dev.to": devto,
            "tumblr": ", ".join(sorted(tumblr_accounts)) or "not configured",
            "substack": self.substack.account_label() if self.substack else SubstackPublisher.saved_account_label(self.settings),
        }

    def confirm_publishing_accounts(self, clients, input_fn=input, output_fn=print):
        """Let the operator keep or update destination accounts before posting."""
        while True:
            accounts = self.publishing_accounts(clients)
            output_fn("\nCurrent publishing accounts:")
            output_fn(f"Blogger : {accounts['blogger']}")
            output_fn("1. Update Blogger account")
            output_fn(f"Dev.to  : {accounts['dev.to']}")
            output_fn("2. Update Dev.to account")
            output_fn(f"Tumblr  : {accounts['tumblr']}")
            output_fn("3. Update Tumblr account")
            output_fn(f"Substack: {accounts['substack']}")
            output_fn("4. Update Substack account")
            choice = input_fn("Proceed with current accounts? Y = continue, N = back, or 1, 2, 3, 4 to update: ").strip().casefold()
            if choice == "y": return True
            if choice == "n": return False
            if choice == "1":
                output_fn("\nTo use a new Blogger account: choose Add another Blogger account. A browser will open; sign in to that Google account and approve access. Then choose the Blogger blog for each selected client.")
                account = self.choose_account(input_fn=input_fn, output_fn=output_fn)
                if account:
                    self._configure_blogger_defaults(clients, account, input_fn, output_fn)
                continue
            if choice == "2":
                output_fn("\nGet a Dev.to key: click your profile picture -> Settings -> Extensions -> DEV Community API Keys -> Generate API Key. Copy the key, then paste it below.")
                key = input_fn("Paste Dev.to API key: ").strip()
                if key:
                    self._update_env("DEVTO_API_KEY", key)
                    self.settings = replace(self.settings, devto_api_key=key)
                else:
                    output_fn("Dev.to API key was not changed.")
                continue
            if choice == "3":
                output_fn("\nFirst update these four values in .env: TUMBLR_CONSUMER_KEY, TUMBLR_CONSUMER_SECRET, TUMBLR_OAUTH_TOKEN, and TUMBLR_OAUTH_TOKEN_SECRET. Then restart the program before publishing. Enter the full blog hostname below, for example: USERNAME.tumblr.com")
                registry = self.registry.load()
                for client in clients:
                    identifier = input_fn(f"Tumblr blog hostname for {client.project_client} (leave blank to keep current): ").strip().rstrip("/")
                    identifier = re.sub(r"^https?://", "", identifier, flags=re.I)
                    if identifier: registry[client.site_id]["tumblrBlogIdentifier"] = identifier
                self.registry.save(registry)
                continue
            if choice == "4":
                self._substack(input_fn, output_fn).ensure_authenticated(force_login=True)
                continue
            output_fn("Enter Y, N, 1, 2, 3, or 4.")

    def _update_env(self, key, value):
        env_file = self.settings.project_root / ".env"
        text = env_file.read_text(encoding="utf-8") if env_file.exists() else ""
        line = f"{key}={value}"
        pattern = re.compile(rf"(?m)^{re.escape(key)}=.*$")
        text = pattern.sub(line, text) if pattern.search(text) else text.rstrip() + "\n" + line + "\n"
        env_file.write_text(text, encoding="utf-8")

    def _configure_blogger_defaults(self, clients, account, input_fn, output_fn):
        blogger = self.accounts.service_for(account)
        blogs = blogger.list_accessible_blogs()
        if not blogs:
            raise RuntimeError("Selected Blogger account has no author/admin access to any Blogger site")
        registry = self.registry.load()
        for client in clients:
            output_fn(f"\nChoose Blogger blog for {client.project_client}:")
            for index, blog in enumerate(blogs, 1): output_fn(f"{index}. {blog.get('name')} ({blog.get('url', '')})")
            choice = input_fn("Select blog number: ").strip()
            if not choice.isdigit() or not 1 <= int(choice) <= len(blogs):
                raise RuntimeError(f"No valid Blogger blog selected for {client.project_client}")
            blog = blogs[int(choice) - 1]
            record = registry[client.site_id]
            record["defaultPublishingAccount"] = account["id"]
            record["bloggerBlogId"] = str(blog["id"])
            record["bloggerWebsiteURL"] = str(blog.get("url", ""))
        self.registry.save(registry)

    def _record_publish_result(self, sheet_id, row, post, publisher_label, mode):
        last_error = None
        for attempt in range(3):
            try:
                self.sheet.update_publish_result(sheet_id, row.row_number, post, publisher_label, mode)
                return
            except Exception as exc:
                last_error = exc
                if attempt < 2: time.sleep(2)
        raise RuntimeError(f"post succeeded but its link could not be added to the sheet: {last_error}")

    def _publish_row(self, client, row, title, content, source_document_id, mode, input_fn, output_fn):
        if row.publish_site == "blogger":
            blogger, blog, account = self._blogger_destination(client, input_fn, output_fn)
            recovery_id = self._recovery_id(client.site_id, row.row_number, blog["id"])
            post = blogger.upsert(str(blog["id"]), row.blogger_post_id or recovery_id, title, content, mode)
            self._remember(client.site_id, row.row_number, blog, post, account, mode)
            return {**post, "site": "blogger"}, account["label"]
        if row.publish_site == "dev.to":
            post = DevToService(self.settings.devto_api_key).create(title, content, mode)
            self._remember_external(client.site_id, row.row_number, "dev.to", post, mode)
            return {**post, "site": "dev.to"}, "Dev.to default account"
        if row.publish_site == "substack":
            result = self._substack(input_fn, output_fn).publish(title, content, source_document_id, mode)
            if not result.success: raise RuntimeError(result.error or "Substack publishing failed")
            self._remember_external(client.site_id, row.row_number, "substack", {"id": result.post_id or result.draft_id, "url": result.url}, mode)
            return {"id": result.post_id or result.draft_id, "url": result.url, "published": result.published_at, "site": "substack"}, f"Substack: {self.substack.account_label()}"
        record = self.registry.load().get(client.site_id, {})
        identifier = str(record.get("tumblrBlogIdentifier") or "").strip()
        if not identifier:
            identifier = input_fn(f"Tumblr blog identifier for {client.project_client} (for example, yourblog.tumblr.com): ").strip()
            if not identifier: raise RuntimeError("Tumblr blog identifier is required")
            registry = self.registry.load(); registry[client.site_id]["tumblrBlogIdentifier"] = identifier; self.registry.save(registry)
        post = TumblrService(self.settings.tumblr_consumer_key, self.settings.tumblr_consumer_secret, self.settings.tumblr_oauth_token, self.settings.tumblr_oauth_token_secret).create(identifier, title, content, mode)
        self._remember_external(client.site_id, row.row_number, "tumblr", post, mode)
        return {**post, "site": "tumblr"}, f"Tumblr: {identifier}"

    def _substack(self, input_fn=input, output_fn=print):
        if self.substack is None:
            self.substack = SubstackPublisher(self.settings, input_fn=input_fn, output_fn=output_fn)
        return self.substack

    def _has_substack_rows(self, clients):
        for client in clients:
            sheet_id = self.spreadsheets.require_editable_spreadsheet(client.row.sheet_url)["id"]
            self.sheet.ensure_workflow_tab(sheet_id)
            if any(row.approved_blog.casefold() == "yes" and row.posted.casefold() != "yes" and DOC_URL.search(row.generated_blog) and row.publish_site == "substack" for row in self.sheet.read_publish_rows(sheet_id)):
                return True
        return False

    def _blogger_destination(self, client, input_fn, output_fn):
        record = self.registry.load().get(client.site_id, {})
        account_id = str(record.get("defaultPublishingAccount") or "")
        account = next((item for item in self.accounts.list_accounts() if item.get("id") == account_id), None)
        if not account:
            output_fn(f"\nBlogger default account required for {client.project_client}")
            account = self.choose_account(input_fn, output_fn)
            if not account: raise RuntimeError("No Blogger account selected")
        blogger = self.accounts.service_for(account)
        blogs = blogger.list_accessible_blogs()
        if not blogs: raise RuntimeError("This account has no Blogger sites with author/admin access")
        blog = self._resolve_blog(client, blogs, account, input_fn, output_fn)
        if not blog: raise RuntimeError("No Blogger site selected")
        return blogger, blog, account

    def _resolve_blog(self, client, blogs, account, input_fn, output_fn):
        registry = self.registry.load(); record = registry.get(client.site_id, {})
        saved = str(record.get("bloggerBlogId", ""))
        matched = next((item for item in blogs if str(item.get("id")) == saved), None)
        if matched: return matched
        if saved: raise RuntimeError(f"Selected account has no author/admin access to configured Blogger Blog ID {saved}")
        output_fn(f"\nChoose Blogger site for {client.project_client}:")
        for index, item in enumerate(blogs, 1): output_fn(f"{index}. {item.get('name')} ({item.get('url', '')})")
        output_fn("S. Skip this client")
        choice = input_fn("Select site: ").strip()
        if choice.casefold() == "s": return None
        if not choice.isdigit() or not 1 <= int(choice) <= len(blogs): raise RuntimeError("No valid Blogger site selected")
        matched = blogs[int(choice)-1]
        record["bloggerBlogId"] = str(matched["id"]); record["bloggerWebsiteURL"] = str(matched.get("url", "")); record["defaultPublishingAccount"] = account["id"]
        registry[client.site_id] = record; self.registry.save(registry)
        return matched

    def _recovery_id(self, site_id, row_number, blog_id):
        record = self.registry.load().get(site_id, {})
        item = record.get("bloggerPosts", {}).get(str(row_number), {})
        return str(item.get("postId", "")) if str(item.get("blogId", "")) == str(blog_id) else ""

    def _remember(self, site_id, row_number, blog, post, account, mode):
        registry = self.registry.load(); record = registry[site_id]
        record.setdefault("bloggerPosts", {})[str(row_number)] = {"blogId": str(blog["id"]), "postId": str(post["id"]), "url": str(post.get("url", "")), "accountId": account["id"], "mode": mode}
        self.registry.save(registry)

    def _remember_external(self, site_id, row_number, destination, post, mode):
        registry = self.registry.load(); record = registry[site_id]
        record.setdefault("externalPosts", {}).setdefault(destination, {})[str(row_number)] = {"postId": str(post.get("id") or ""), "url": str(post.get("url") or ""), "mode": mode}
        self.registry.save(registry)


def build_blog_publishing_workflow(settings: Settings) -> BlogPublishingService:
    credentials = GoogleAuthService(settings.google_credentials_file, settings.google_token_file).authenticate()
    sheets = build("sheets", "v4", credentials=credentials, cache_discovery=False)
    drive = build("drive", "v3", credentials=credentials, cache_discovery=False)
    docs = build("docs", "v1", credentials=credentials, cache_discovery=False)
    return BlogPublishingService(
        MasterSheetService(sheets, settings.master_sheet_id, settings.master_sheet_tab), ClientSpreadsheetService(drive),
        BlogWorkflowSheetService(sheets), ClientRegistryService(settings.registry_file),
        BloggerAccountService(settings.google_credentials_file, settings.blogger_accounts_dir), GoogleDocHtmlService(docs), settings, print,
    )
