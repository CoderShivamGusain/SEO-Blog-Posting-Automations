from __future__ import annotations
import logging, re, time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from services.google_retry import build

from config.settings import Settings
from prompts.blog_generation import build_brief_prompt, build_part1_prompt, build_part2_prompt
from services.blog_markdown_parser import parse_blog_markdown
from services.blog_validation import blog_word_count, validate_blog
from services.blog_cleanup import clean_markdown, ensure_country, ensure_keywords
from services.blog_workflow_sheet_service import BlogWorkflowSheetService
from services.client_registry_service import ClientRegistryService
from services.client_spreadsheet_service import ClientSpreadsheetService
from services.google_auth_service import GoogleAuthService
from services.google_doc_service import GoogleDocService
from services.groq_client import FINAL_BLOG_SCHEMA, GroqClient
from services.groq_daily_usage import GroqDailyUsage
from services.master_sheet_service import MasterSheetService
from services.active_client import ActiveClient

logger = logging.getLogger(__name__)
DOC_URL = re.compile(r"https://docs\.google\.com/document/d/([A-Za-z0-9_-]+)")
GENERATION_VERSION = "three-stage-client-aware-v4-simple-json-no-local-cap"

@dataclass
class ClientBlogResult:
    name: str; approved_rows: int = 0; documents_created: int = 0; documents_reused: int = 0
    valid_documents_skipped: int = 0; failures: list[str] = field(default_factory=list)
    @property
    def state(self):
        if self.failures and (self.documents_created or self.documents_reused): return "partial"
        return "failed" if self.failures else "completed"

@dataclass
class BlogRunSummary:
    results: list[ClientBlogResult]
    def __str__(self):
        lines = ["Groq blog run finished"]
        for r in self.results:
            lines += ["", "", f"{r.name}: {r.state}", f"  Approved rows checked: {r.approved_rows}",
                      f"  Google Docs created: {r.documents_created}", f"  Existing/recovered Docs reused: {r.documents_reused}",
                      f"  Row errors: {len(r.failures)}"]
            if r.failures: lines.append(f"  Errors: {'; '.join(r.failures[:3])}")
        return "\n".join(lines)

class BlogGenerationService:
    def __init__(self, settings, master, spreadsheets, workflow_sheet, registry, groq, documents, daily_usage, progress_fn=None,
                 sleep_fn=time.sleep, monotonic_fn=time.monotonic):
        self.settings, self.master, self.spreadsheets, self.workflow_sheet = settings, master, spreadsheets, workflow_sheet
        self.registry_service, self.groq, self.documents, self.daily_usage = registry, groq, documents, daily_usage
        self.progress_fn = progress_fn
        self.sleep_fn, self.monotonic_fn = sleep_fn, monotonic_fn
        self._last_generation_finished = None
    @staticmethod
    def _timestamp(): return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    def _progress(self, message):
        logger.info(message)
        if self.progress_fn: self.progress_fn(f"[{self._timestamp()}] {message}")
    def list_active_clients(self):
        self.master.validate_access(); self.master.ensure_headers(); registry = self.registry_service.load(); active = []
        for row in self.master.read_rows():
            if row.working_status.casefold() not in {"true", "yes", "1"}: continue
            matches = [(key, value) for key, value in registry.items() if isinstance(value, dict) and str(value.get("projectClient", "")).strip().casefold() == row.project_client.casefold()]
            if len(matches) != 1:
                active.append(ActiveClient("", row.project_client, "", row, {}, "Missing or ambiguous internal client mapping")); continue
            site_id, record = matches[0]; active.append(ActiveClient(site_id, row.project_client, str(record.get("domain", "")), row, record))
        return active
    def run(self, clients):
        self.groq.verify()
        self._progress(f"Blog generation pipeline={GENERATION_VERSION} | text chunks + final json_object | no local token cap")
        return BlogRunSummary([self._process_client(client) for client in clients])
    def _process_client(self, client):
        result = ClientBlogResult(client.project_client)
        try:
            if client.mapping_error: raise RuntimeError(client.mapping_error)
            sheet_id = self.spreadsheets.require_editable_spreadsheet(client.row.sheet_url)["id"]
            folder_id = str(client.registry.get("googleDriveFolderId") or "").strip()
            if not folder_id: raise RuntimeError("Google Drive folder mapping is missing")
            self._progress(f"Client {client.project_client} | reading monthly sheet...")
            self.workflow_sheet.ensure_workflow_tab(sheet_id)
            approved = [row for row in self.workflow_sheet.read_blog_rows(sheet_id) if row.approve_keyword.casefold() == "yes"]
            self._progress(f"Client {client.project_client} | monthly sheet read successful")
            result.approved_rows = len(approved)
            self._progress(f"Client {client.project_client} | approved rows found={len(approved)}")
            for row in approved:
                try:
                    document_id = self._document_id(row.generated_blog)
                    if document_id and self.documents.valid_document(document_id, folder_id):
                        result.valid_documents_skipped += 1
                        continue
                    self._progress(f"Client {client.project_client} | row {row.row_number} | topic={row.topic!r} | checking status")
                    recovered = self._recover_document(client, row, folder_id)
                    if recovered:
                        self.workflow_sheet.update_generated_blog(sheet_id, row.row_number, recovered); result.documents_reused += 1
                        self._progress(f"Client {client.project_client} | row {row.row_number} | topic={row.topic!r} | recovered existing Google Doc")
                        continue
                    self.daily_usage.ensure_available()
                    self._wait_between_blogs(client, row)
                    self._progress(f"Client {client.project_client} | row {row.row_number} | topic={row.topic!r} | Groq generation started")
                    try:
                        progress = self._load_progress(client, row)
                        total_usage = 0
                        brief = progress.get("brief") if progress else ""
                        if not brief:
                            brief, usage_brief = self._generate_text(
                                build_brief_prompt(row, client.row.client_details), "blog_brief_text"
                            )
                            total_usage += int(usage_brief.get("total_tokens") or 0)
                            self._save_progress(client, row, brief=brief)
                            self._progress(f"Client {client.project_client} | row {row.row_number} | article brief saved")
                        part1 = progress.get("part1") if progress else ""
                        if part1:
                            self._progress(f"Client {client.project_client} | row {row.row_number} | resumed saved Part 1")
                        else:
                            part1, usage1 = self._generate_text(
                                build_part1_prompt(row, brief, client.row.client_details), "blog_part_1"
                            )
                            total_usage += int(usage1.get("total_tokens") or 0)
                            self._save_progress(client, row, brief=brief, part1=part1)
                            self._progress(f"Client {client.project_client} | row {row.row_number} | Part 1 saved")
                        final_prompt = build_part2_prompt(row, brief, part1, client.row.client_details)
                        blog, usage3, _ = self._generate_part(
                            final_prompt, FINAL_BLOG_SCHEMA, "blog_final", lambda value: self._validate_final_blog(value, row), lambda value: self._normalize_blog(value, row)
                        )
                        total_usage += int(usage3.get("total_tokens") or 0)
                        self._progress(f"Client {client.project_client} | row {row.row_number} | final article assembled and validated | words={blog.get('word_count', 'unknown')}")
                        document = self.documents.create_formatted(self._for_document(blog), folder_id)
                        self._remember_document(client, row, document, blog["title"])
                        self.workflow_sheet.update_generated_blog(sheet_id, row.row_number, document["url"])
                        remaining_daily = self.daily_usage.record_success(); result.documents_created += 1
                        self._clear_progress(client, row)
                        token_text = usage3.get("remaining_tokens")
                        if total_usage and not 4500 <= total_usage <= 6000:
                            self._progress(f"Client {client.project_client} | row {row.row_number} | token usage warning: {total_usage} outside target 4,500-6,000")
                        self._progress(f"Client {client.project_client} | row {row.row_number} | title={blog['title']!r} | completed | total API tokens={total_usage or 'unavailable'} | approximate remaining model tokens={token_text if token_text is not None else 'unavailable'} | daily blogs remaining={remaining_daily}")
                    finally:
                        self._last_generation_finished = self.monotonic_fn()
                except Exception as exc:
                    result.failures.append(f"row {row.row_number} ({row.topic}): {exc}")
                    self._progress(f"Client {client.project_client} | row {row.row_number} | topic={row.topic!r} | FAILED: {exc}")
                    try: self.workflow_sheet.update_row_status(sheet_id, row.row_number, "Generation Failed")
                    except Exception: pass
        except Exception as exc: result.failures.append(str(exc))
        return result
    def _generate_part(self, prompt, schema, schema_name, validator, normalizer=None):
        corrected = False
        value, usage = self.groq.generate(prompt, schema, schema_name)
        if normalizer: value = normalizer(value)
        total_tokens = int(usage.get("total_tokens") or 0)
        errors = validator(value)
        for correction_attempt in range(3):
            if not errors: break
            corrected = True
            self._progress(f"{schema_name} | correction {correction_attempt + 1}/3 | " + "; ".join(errors[:6]))
            value, correction_usage = self.groq.generate(prompt, schema, schema_name, errors, value)
            if normalizer: value = normalizer(value)
            total_tokens += int(correction_usage.get("total_tokens") or 0)
            usage = correction_usage
            errors = validator(value)
        if errors: raise RuntimeError(f"{schema_name} validation failed: {'; '.join(errors[:6])}")
        usage["total_tokens"] = total_tokens
        return value, usage, corrected

    def _generate_text(self, prompt, operation_name):
        value, usage = self.groq.generate_text(prompt, operation_name)
        return value, usage

    @staticmethod
    def _validate_final_blog(blog, row):
        errors = validate_blog(blog, row, min_words=1, max_words=10_000)
        return [error for error in errors if not error.startswith("blog must contain") and not error.startswith("word_count must equal")]
    def _wait_between_blogs(self, client, row):
        if self._last_generation_finished is None: return
        remaining = 20 - (self.monotonic_fn() - self._last_generation_finished)
        if remaining > 0:
            self._progress(f"Client {client.project_client} | row {row.row_number} | waiting {remaining:.0f}s before next blog generation")
            self.sleep_fn(remaining)
    @staticmethod
    def _signature(row): return "|".join((row.topic, row.primary_keyword, row.country, row.service))
    def _load_progress(self, client, row):
        progress = self.registry_service.load().get(client.site_id, {}).get("groqBlogProgress", {}).get(str(row.row_number), {})
        if progress.get("version") != GENERATION_VERSION or progress.get("signature") != self._signature(row):
            return {}
        brief = progress.get("brief")
        part1 = progress.get("part1")
        if not isinstance(brief, str) or not brief.strip(): return {}
        if not isinstance(part1, str) or not part1.strip(): return {"brief": brief}
        return {"brief": brief, "part1": part1}

    def _save_progress(self, client, row, brief, part1=None):
        registry = self.registry_service.load(); record = registry[client.site_id]
        progress = record.setdefault("groqBlogProgress", {}).setdefault(str(row.row_number), {})
        progress.update({"version": GENERATION_VERSION, "signature": self._signature(row), "brief": brief})
        if part1 is not None: progress["part1"] = part1
        self.registry_service.save(registry)

    def _clear_progress(self, client, row):
        registry = self.registry_service.load(); progress = registry.get(client.site_id, {}).get("groqBlogProgress", {})
        progress.pop(str(row.row_number), None)
        if not progress: registry.get(client.site_id, {}).pop("groqBlogProgress", None)
        self.registry_service.save(registry)
    def _normalize_blog(self, blog, row):
        """Apply safe Markdown/country/keyword cleanup without enforcing a word-count range."""
        markdown = ensure_keywords(ensure_country(clean_markdown(blog["blog_markdown"]), row), row)
        conclusion = re.search(
            r"(?ims)^##\s+(?:conclusion|final thoughts|key takeaways|wrapping up)\b.*?(?=^##\s+|\Z)",
            markdown,
        )
        conclusion_text = conclusion.group(0) if conclusion else ""
        if not re.search(r"\b(contact|consult|speak|help|support|discuss|reach out|schedule)\b", conclusion_text, re.I):
            service = str(row.service or "this service").strip()
            cta = (
                f"\n\nFor practical guidance about {service}, contact a qualified provider "
                "to discuss your goals and next steps."
            )
            if conclusion:
                markdown = markdown[:conclusion.end()].rstrip() + cta + markdown[conclusion.end():]
            else:
                markdown = markdown.rstrip() + cta
        normalized = dict(blog)
        normalized["blog_markdown"] = markdown
        h1 = re.search(r"(?m)^#\s+(.+?)\s*$", markdown)
        title = (h1.group(1).strip() if h1 else row.topic.strip()) or "SEO Article"
        normalized["title"] = title
        normalized["meta_title"] = title[:60].rstrip()
        description = f"Practical guidance on {row.topic} for businesses in {row.country}."
        normalized["meta_description"] = description[:155].rstrip()
        normalized["slug"] = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:90].strip("-")
        normalized["word_count"] = blog_word_count(normalized)
        return normalized
    @staticmethod
    def _for_document(blog):
        parsed = parse_blog_markdown(blog["blog_markdown"])
        parsed.update({key: blog[key] for key in ("title", "meta_title", "meta_description", "slug")})
        return parsed
    @staticmethod
    def _document_id(url):
        match = DOC_URL.search(str(url or "")); return match.group(1) if match else ""
    def _recover_document(self, client, row, folder_id):
        registry = self.registry_service.load(); saved = registry.get(client.site_id, {}).get("blogDocuments", {}).get(str(row.row_number), {})
        if saved.get("signature") != self._signature(row): return ""
        document_id = str(saved.get("id") or "")
        return f"https://docs.google.com/document/d/{document_id}/edit" if document_id and self.documents.valid_document(document_id, folder_id) else ""
    def _remember_document(self, client, row, document, title):
        registry = self.registry_service.load(); registry[client.site_id].setdefault("blogDocuments", {})[str(row.row_number)] = {
            "id": document["id"], "title": title, "signature": self._signature(row),
        }; self.registry_service.save(registry)

def build_blog_generation_workflow(settings: Settings):
    credentials = GoogleAuthService(settings.google_credentials_file, settings.google_token_file).authenticate()
    sheets = build("sheets", "v4", credentials=credentials, cache_discovery=False)
    drive = build("drive", "v3", credentials=credentials, cache_discovery=False)
    docs = build("docs", "v1", credentials=credentials, cache_discovery=False)
    return BlogGenerationService(
        settings, MasterSheetService(sheets, settings.master_sheet_id, settings.master_sheet_tab),
        ClientSpreadsheetService(drive), BlogWorkflowSheetService(sheets), ClientRegistryService(settings.registry_file),
        GroqClient(settings.groq_api_key, settings.groq_primary_model, settings.groq_secondary_model, settings.groq_api_base, settings.groq_timeout, settings.groq_max_completion_tokens),
        GoogleDocService(drive, docs), GroqDailyUsage(settings.groq_usage_file, settings.groq_daily_blog_limit), progress_fn=print,
    )
