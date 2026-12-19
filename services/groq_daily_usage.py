from __future__ import annotations
import json, os, tempfile
from datetime import datetime


class DailyBlogLimitError(RuntimeError): pass


class GroqDailyUsage:
    def __init__(self, path, daily_limit=25, now_fn=None):
        self.path, self.daily_limit, self.now_fn = path, daily_limit, now_fn or datetime.now

    def count_today(self): return int(self._load().get(self.now_fn().date().isoformat(), 0))
    def ensure_available(self):
        if self.count_today() >= self.daily_limit: raise DailyBlogLimitError(f"Daily Groq blog limit reached ({self.daily_limit})")
    def record_success(self):
        data, today = self._load(), self.now_fn().date().isoformat(); current = int(data.get(today, 0))
        if current >= self.daily_limit: raise DailyBlogLimitError(f"Daily Groq blog limit reached ({self.daily_limit})")
        self._save({today: current + 1}); return self.daily_limit - current - 1
    def _load(self):
        if not self.path.exists(): return {}
        try:
            value = json.loads(self.path.read_text(encoding="utf-8")); return value if isinstance(value, dict) else {}
        except (OSError, ValueError): return {}
    def _save(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix="groq_usage_", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2, sort_keys=True); stream.write("\n"); stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary): os.unlink(temporary)
