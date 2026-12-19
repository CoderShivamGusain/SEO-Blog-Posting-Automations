from __future__ import annotations

from urllib.parse import urlparse
from datetime import date, timedelta
import re
import time

import requests

from models.client import ClientProject

SE_RANKING_BASE = "https://api.seranking.com"
COUNTRY_GROUP_ALIASES = {
    "us", "usa", "united states", "united states of america", "uk", "united kingdom",
    "uae", "united arab emirates", "india", "japan", "canada", "australia", "singapore",
    "germany", "france", "italy", "spain", "netherlands", "ireland", "new zealand",
    "saudi arabia", "qatar", "oman", "bahrain", "kuwait", "south africa",
}


def normalize_domain(value: str | None) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


class SERankingService:
    def __init__(self, api_key: str, session=None, timeout: float = 20.0):
        self.api_key = api_key
        self.session = session or requests.Session()
        self.timeout = timeout
        self._engine_catalog: dict[str, dict] | None = None

    def _system_engines(self) -> dict[str, dict]:
        """Return the global engine catalogue used to resolve country-only engines."""
        if self._engine_catalog is None:
            try:
                payload = self._get("/v1/project-management/system/search-engines")
                items = payload if isinstance(payload, list) else payload.get("data", [])
            except RuntimeError:
                items = []
            self._engine_catalog = {str(item.get("id")): item for item in items}
        return self._engine_catalog

    @staticmethod
    def _country_from_engine(engine: dict, catalogue_engine: dict | None = None) -> str:
        """Extract a country from direct, nested, regional, or catalogue fields."""
        nested_region = engine.get("region") if isinstance(engine.get("region"), dict) else {}
        nested_country = engine.get("country") if isinstance(engine.get("country"), dict) else {}
        value = (
            nested_country.get("name") or nested_country.get("title")
            or engine.get("country_name")
            or (engine.get("country") if isinstance(engine.get("country"), str) else "")
        )
        if value:
            return str(value).split(",")[-1].strip()

        name = str((catalogue_engine or {}).get("name") or "").strip()
        country = re.sub(r"^(google|bing|yahoo|yandex|baidu)\s+", "", name, flags=re.I).strip()
        if country and country != name:
            return country

        # region_name is a city/region in SE Ranking, so it is only a fallback
        # when the country search-engine catalogue did not resolve.
        region = engine.get("region_name") or nested_region.get("country_name") or nested_region.get("country") or nested_region.get("name")
        return str(region or "").split(",")[-1].strip()

    @staticmethod
    def _country_from_group(group_name: str, engine_catalogue: dict[str, dict]) -> str:
        """Return a country only when the keyword group itself is country-named."""
        label = " ".join(str(group_name or "").split()).strip()
        normalized = label.casefold()
        catalogue_countries = {
            SERankingService._country_from_engine({}, item).casefold()
            for item in engine_catalogue.values()
            if SERankingService._country_from_engine({}, item)
        }
        if normalized in COUNTRY_GROUP_ALIASES or normalized in catalogue_countries:
            return label
        return ""

    def list_projects(self) -> list[ClientProject]:
        payload = self._get("/v1/project-management/sites")
        if not isinstance(payload, list):
            raise RuntimeError("SE Ranking returned an unexpected projects response")
        projects: list[ClientProject] = []
        for site in payload:
            site_id = site.get("id")
            if site_id is None:
                continue
            raw_url = site.get("name") or site.get("url") or site.get("title") or ""
            domain = normalize_domain(raw_url) or normalize_domain(site.get("title"))
            title = str(site.get("title") or "").strip()
            name = domain if title.startswith("http") or title == raw_url else title
            name = name or domain or str(site_id)
            projects.append(ClientProject(str(site_id), name, domain, bool(site.get("is_active", 1))))
        return projects

    def _get(self, path: str, params=None, retries: int = 3):
        last_error = None
        for attempt in range(retries):
            try:
                response = self.session.get(
                    f"{SE_RANKING_BASE}{path}",
                    headers={"Authorization": f"Token {self.api_key}"},
                    params=params,
                    timeout=self.timeout,
                )
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt + 1 < retries:
                        time.sleep(2 ** attempt)
                        continue
                    if response.status_code == 429:
                        raise RuntimeError("SE Ranking rate limit was exhausted; try again later")
                response.raise_for_status()
                return response.json()
            except requests.RequestException as exc:
                last_error = exc
                if attempt + 1 < retries:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"SE Ranking request failed: {exc}") from exc
        raise RuntimeError(f"SE Ranking request failed: {last_error}")

    def fetch_keyword_metrics(self, site_id: str, history_days: int = 30) -> list[dict]:
        keywords_payload = self._get("/v1/project-management/keywords", {"site_id": site_id})
        groups_payload = self._get("/v1/project-management/keywords/groups", {"site_id": site_id})
        engines_payload = self._get("/v1/project-management/sites/search-engines", {"site_id": site_id})
        today = date.today()
        # Keep the requested lookback for decline calculations, but retain up
        # to two years of history so a currently unranked keyword can recover
        # its last-known baseline (the publishing workflow's lost-keyword rule).
        fetch_days = max(int(history_days), 730)
        start = today - timedelta(days=fetch_days + 7)
        positions_payload = self._get(
            "/v1/project-management/sites/positions",
            {
                "site_id": site_id,
                "date_from": start.isoformat(),
                "date_to": today.isoformat(),
                "with_landing_pages": 1,
                "with_content_score": 1,
            },
        )
        keywords = keywords_payload if isinstance(keywords_payload, list) else keywords_payload.get("data", [])
        groups = groups_payload if isinstance(groups_payload, list) else groups_payload.get("data", [])
        engines = engines_payload if isinstance(engines_payload, list) else engines_payload.get("data", [])
        group_names = {str(item.get("id")): str(item.get("name") or "") for item in groups}
        engine_catalogue = self._system_engines()
        engine_info = {
            str(item.get("site_engine_id") or item.get("id")): item
            for item in engines
        }
        keyword_info = {str(item.get("id")): item for item in keywords}
        results: list[dict] = []
        engine_blocks = positions_payload if isinstance(positions_payload, list) else positions_payload.get("data", [])
        for block in engine_blocks:
            engine_id = str(block.get("site_engine_id") or block.get("search_engine_id") or "")
            engine = engine_info.get(engine_id, {})
            global_engine_id = str(engine.get("search_engine_id") or "")
            catalogue_engine = engine_catalogue.get(global_engine_id, {}) if global_engine_id else {}
            engine_name = str(
                engine.get("name") or engine.get("search_engine") or engine.get("title")
                or catalogue_engine.get("name") or engine_id
            )
            location = self._country_from_engine(engine, catalogue_engine)
            for stats in block.get("keywords", []):
                keyword_id = str(stats.get("id"))
                base = keyword_info.get(keyword_id, {})
                group_name = group_names.get(str(base.get("group_id")), "")
                country_group = self._country_from_group(group_name, engine_catalogue)
                history = sorted(stats.get("positions") or [], key=lambda item: str(item.get("date") or ""))
                ranked = [(item, int(item.get("pos") or 0)) for item in history]
                current_raw = ranked[-1][1] if ranked else 0
                target = today - timedelta(days=history_days)
                previous_candidates = [pair for pair in ranked if str(pair[0].get("date") or "") <= target.isoformat()]
                previous_raw = previous_candidates[-1][1] if previous_candidates else (ranked[0][1] if ranked else 0)
                current = current_raw or None
                previous = previous_raw or None
                landing_pages = sorted(stats.get("landing_pages") or [], key=lambda item: str(item.get("date") or ""))
                results.append({
                    "keyword_id": keyword_id,
                    "keyword": str(base.get("name") or stats.get("name") or "").strip(),
                    "current_position": current,
                    "previous_position": previous,
                    "ranking_change": (previous - current) if previous is not None and current is not None else None,
                    "search_volume": int(stats.get("volume") or 0),
                    "ranking_url": str(landing_pages[-1].get("url") or "") if landing_pages else str(base.get("link") or ""),
                    "search_engine": engine_name,
                    "country": country_group or location,
                    "country_source": "keyword_group" if country_group else "search_engine",
                    "keyword_group": group_name,
                    "difficulty": stats.get("content_score"),
                    "competition": stats.get("competition"),
                    "site_engine_id": engine_id,
                })
        if not results:
            for base in keywords:
                results.append({
                    "keyword_id": str(base.get("id")), "keyword": str(base.get("name") or "").strip(),
                    "current_position": None, "previous_position": None, "ranking_change": None,
                    "search_volume": 0, "ranking_url": str(base.get("link") or ""), "search_engine": "",
                    "country": self._country_from_group(group_names.get(str(base.get("group_id")), ""), engine_catalogue),
                    "country_source": "keyword_group",
                    "keyword_group": group_names.get(str(base.get("group_id")), ""),
                    "difficulty": None, "competition": None, "site_engine_id": "",
                })
        results = [item for item in results if item["keyword"]]
        countries_by_keyword: dict[str, list[str]] = {}
        for item in results:
            key = " ".join(re.findall(r"[a-z0-9]+", item["keyword"].casefold()))
            country = str(item.get("country") or "").strip()
            if country and country.casefold() not in {value.casefold() for value in countries_by_keyword.setdefault(key, [])}:
                countries_by_keyword[key].append(country)
        for item in results:
            key = " ".join(re.findall(r"[a-z0-9]+", item["keyword"].casefold()))
            item["country"] = ", ".join(countries_by_keyword.get(key, []))
        return results
