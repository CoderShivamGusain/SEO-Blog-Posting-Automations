from __future__ import annotations
import json, re, time
import requests

class GroqError(RuntimeError): pass
class GroqRetryableError(GroqError): pass

FINAL_BLOG_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "blog_markdown": {"type": "string"},
    },
    "required": ["blog_markdown"],
}

BRIEF_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "title": {"type": "string"}, "meta_title": {"type": "string"},
        "meta_description": {"type": "string"}, "slug": {"type": "string"},
        "search_intent": {"type": "string", "enum": ["informational", "commercial", "transactional"]},
        "target_reader": {"type": "string"},
        "approved_headings": {"type": "array", "items": {"type": "string"}},
        "heading_plan": {"type": "array", "items": {"type": "object", "additionalProperties": False,
            "properties": {
                "h2": {"type": "string"}, "h3s": {"type": "array", "items": {"type": "string"}},
                "key_points": {"type": "array", "items": {"type": "string"}},
                "answer_first": {"type": "string"},
            }, "required": ["h2", "h3s", "key_points", "answer_first"]}},
        "keyword_plan": {"type": "object", "additionalProperties": False, "properties": {
            "primary_keyword": {"type": "object", "additionalProperties": False, "properties": {
                "total_uses": {"type": "integer"}, "placements": {"type": "array", "items": {"type": "string"}},
            }, "required": ["total_uses", "placements"]},
            "secondary_keywords": {"type": "object", "additionalProperties": {
                "type": "object", "additionalProperties": False, "properties": {
                    "total_uses": {"type": "integer"}, "placements": {"type": "array", "items": {"type": "string"}},
                }, "required": ["total_uses", "placements"]
            }},
        }, "required": ["primary_keyword", "secondary_keywords"]},
        "brand_voice_notes": {"type": "string"},
        "geo_entities": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["title", "meta_title", "meta_description", "slug", "search_intent", "target_reader",
                  "approved_headings", "heading_plan", "keyword_plan", "brand_voice_notes", "geo_entities"],
}

PART1_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "title": {"type": "string"}, "meta_title": {"type": "string"},
        "meta_description": {"type": "string"}, "h1": {"type": "string"},
        "part1_headings": {"type": "array", "items": {"type": "string"}},
        "covered_points": {"type": "array", "items": {"type": "string"}},
        "keyword_usage": {"type": "object", "additionalProperties": False, "properties": {
            "primary": {"type": "integer"}, "secondary_counts": {"type": "object", "additionalProperties": {"type": "integer"}},
        }, "required": ["primary", "secondary_counts"]}, "markdown": {"type": "string"},
    },
    "required": ["title", "meta_title", "meta_description", "h1", "part1_headings", "covered_points", "keyword_usage", "markdown"],
}
PART2_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "covered_points": {"type": "array", "items": {"type": "string"}},
        "keyword_usage": {"type": "object", "additionalProperties": False, "properties": {
            "primary": {"type": "integer"}, "secondary_counts": {"type": "object", "additionalProperties": {"type": "integer"}},
        }, "required": ["primary", "secondary_counts"]},
        "remaining_markdown": {"type": "string"},
        "faqs": {"type": "array", "minItems": 5, "maxItems": 5, "items": {"type": "object", "additionalProperties": False,
            "properties": {"question": {"type": "string"}, "answer": {"type": "string"}},
            "required": ["question", "answer"]}},
        "conclusion": {"type": "string"},
        "cta": {"type": "string"},
    },
    "required": ["covered_points", "keyword_usage", "remaining_markdown", "faqs", "conclusion", "cta"],
}

def parse_json_response(content):
    """Recover a complete fenced object, but never guess missing text or brackets."""
    text = str(content or '').strip()
    fence = re.fullmatch(r'```(?:json)?\s*([\s\S]*?)\s*```', text, flags=re.I)
    if fence: text = fence[1].strip()
    result = json.loads(text)
    if not isinstance(result, dict): raise ValueError('Expected a JSON object')
    return result

def _seconds(value):
    text = str(value or "").strip(); total = 0.0
    for amount, unit in re.findall(r"([0-9.]+)(ms|s|m|h)", text):
        total += float(amount) * {"ms": .001, "s": 1, "m": 60, "h": 3600}[unit]
    return total

class GroqClient:
    def __init__(self, api_key, primary_model, secondary_model, base_url="https://api.groq.com/openai/v1",
                 timeout=180, max_completion_tokens=3500, session=None, sleep_fn=time.sleep):
        self.api_key, self.primary_model, self.secondary_model = api_key, primary_model, secondary_model
        self.base_url, self.timeout, self.max_completion_tokens = base_url.rstrip("/"), timeout, max_completion_tokens
        self.session, self.sleep_fn = session or requests.Session(), sleep_fn
        self.remaining_tokens, self.reset_tokens_seconds = None, 0.0
    def verify(self):
        if not self.api_key: raise GroqError("GROQ_API_KEY is missing")

    def generate_text(self, prompt, operation_name):
        """Generate an unconstrained text chunk without JSON/schema validation."""
        last_error = None
        for model in (self.primary_model, self.secondary_model):
            for attempt in range(3):
                try:
                    return self._request_text(model, prompt, operation_name)
                except GroqRetryableError as exc:
                    last_error = exc
                    if attempt < 2: self.sleep_fn(2 ** attempt)
        raise GroqError(f"Groq {operation_name} failed on both models: {last_error}")
    def generate(self, prompt, schema, schema_name, correction_errors=None, previous_response=None):
        """Generate one JSON object and validate its fields in application code.

        Groq's strict json_schema response format is intentionally not used here.
        Dynamic keyword maps and nested schemas are rejected by some Groq models
        even when they are valid JSON Schema.  json_object keeps the transport
        contract small; the caller still parses and validates the returned object.
        """
        messages = [{"role": "user", "content": prompt}]
        if correction_errors:
            messages += [
                {"role": "assistant", "content": json.dumps(previous_response or {}, ensure_ascii=False, separators=(',', ':'))},
                {"role": "user", "content": "Return the complete corrected JSON. Fix only:\n- " + "\n- ".join(correction_errors)},
            ]
        last_error = None
        for model in (self.primary_model, self.secondary_model):
            for attempt in range(3):
                try: return self._request(model, messages, schema, schema_name)
                except GroqRetryableError as exc:
                    last_error = exc
                    if 'JSON' in str(exc):
                        repair = "Return one complete JSON object only, no fences. Keep the requested section within its stated word range. Use concise prose and finish every required field."
                        if messages[-1].get('content') != repair:
                            messages.append({'role': 'user', 'content': repair})
                    if attempt < 2: self.sleep_fn(2 ** attempt)
        raise GroqError(f"Groq generation failed on both models: {last_error}")
    def _wait_for_capacity(self, required_tokens):
        if self.remaining_tokens is not None and self.remaining_tokens < required_tokens:
            self.sleep_fn(max(self.reset_tokens_seconds, 1.0))
            self.remaining_tokens = None

    @staticmethod
    def _estimate_input_tokens(text):
        """Use a practical estimate for normal English prompts.

        The previous three-characters-per-token estimate over-counted large
        English briefs and caused safe requests to be rejected locally.
        """
        return len(str(text or "")) // 4 + 1

    @staticmethod
    def _fit_completion_limit(estimated_input, requested_limit):
        """Return the requested output budget without imposing a fake context cap.

        The previous local 8,000-token ceiling was lower than the configured
        Groq model context and rejected valid final-assembly requests before
        they were sent.  The API remains responsible for its actual context
        limit.
        """
        return requested_limit

    def _request(self, model, messages, schema, schema_name):
        estimated_input = self._estimate_input_tokens(
            "\n".join(str(item.get("content") or "") for item in messages)
        )
        completion_limit = min(self.max_completion_tokens, 3500)
        estimated_request = estimated_input + completion_limit
        self._wait_for_capacity(estimated_request)
        try:
            response = self.session.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={"model": model, "messages": messages, "temperature": .4,
                      "max_completion_tokens": completion_limit, "reasoning_effort": "low",
                      "response_format": {"type": "json_object"}}, timeout=self.timeout)
        except requests.Timeout as exc: raise GroqRetryableError("Groq request timed out") from exc
        except requests.RequestException as exc: raise GroqRetryableError(f"Groq network error: {exc}") from exc
        self._capture_limits(response.headers)
        if response.status_code in {413, 429} or response.status_code >= 500:
            raise GroqRetryableError(f"Groq temporary HTTP {response.status_code}")
        if response.status_code == 400 and "json_validate_failed" in response.text:
            raise GroqRetryableError("Groq stopped before completing valid structured JSON")
        if response.status_code >= 400: raise GroqError(f"Groq HTTP {response.status_code}: {response.text[:300]}")
        try:
            body = response.json()
            choice = body['choices'][0]
            if choice.get('finish_reason') == 'length': raise ValueError('Truncated JSON response')
            result = parse_json_response(choice['message']['content'])
        except (ValueError, KeyError, IndexError, TypeError) as exc: raise GroqRetryableError("Groq returned malformed JSON") from exc
        usage = dict(body.get("usage") or {}); usage["model"] = body.get("model") or model
        usage["remaining_tokens"] = self.remaining_tokens
        return result, usage

    def _request_text(self, model, prompt, operation_name):
        messages = [{"role": "user", "content": prompt}]
        estimated_input = self._estimate_input_tokens(prompt)
        completion_limit = min(self.max_completion_tokens, 3500)
        estimated_request = estimated_input + completion_limit
        self._wait_for_capacity(estimated_request)
        try:
            response = self.session.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                json={"model": model, "messages": messages, "temperature": .4,
                      "max_completion_tokens": completion_limit, "reasoning_effort": "low"},
                timeout=self.timeout,
            )
        except requests.Timeout as exc: raise GroqRetryableError(f"Groq {operation_name} timed out") from exc
        except requests.RequestException as exc: raise GroqRetryableError(f"Groq {operation_name} network error: {exc}") from exc
        self._capture_limits(response.headers)
        if response.status_code in {413, 429} or response.status_code >= 500:
            raise GroqRetryableError(f"Groq {operation_name} temporary HTTP {response.status_code}")
        if response.status_code >= 400:
            raise GroqError(f"Groq HTTP {response.status_code}: {response.text[:300]}")
        try:
            body = response.json()
            content = str(body["choices"][0]["message"].get("content") or "").strip()
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise GroqRetryableError(f"Groq {operation_name} returned no text") from exc
        if not content: raise GroqRetryableError(f"Groq {operation_name} returned empty text")
        usage = dict(body.get("usage") or {})
        usage["model"] = body.get("model") or model
        usage["remaining_tokens"] = self.remaining_tokens
        return content, usage
    def _capture_limits(self, headers):
        remaining = headers.get("x-ratelimit-remaining-tokens")
        self.remaining_tokens = int(remaining) if str(remaining or "").isdigit() else None
        self.reset_tokens_seconds = max(
            _seconds(headers.get("x-ratelimit-reset-tokens")),
            _seconds(str(headers.get("retry-after") or "") + "s"),
        )
