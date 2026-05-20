import json
import time
from pathlib import Path

_LIMIT = 100_000
_FILE = Path(__file__).parent / ".cache" / "quota.json"
_DAY = 86_400
_TOKENS_PER_SEARCH = 14_000


def _load() -> dict:
    try:
        data = json.loads(_FILE.read_text())
        if time.time() - data.get("day_start", 0) < _DAY:
            return data
    except Exception:
        pass
    return {"day_start": time.time(), "used": 0}


def _save(data: dict) -> None:
    _FILE.parent.mkdir(exist_ok=True)
    _FILE.write_text(json.dumps(data))


def record(tokens: int) -> None:
    data = _load()
    data["used"] = data.get("used", 0) + tokens
    _save(data)


def status() -> dict:
    data = _load()
    used = data.get("used", 0)
    remaining = max(0, _LIMIT - used)
    reset_in = max(0, _DAY - (time.time() - data.get("day_start", time.time())))
    hours, rem = divmod(int(reset_in), 3600)
    minutes = rem // 60
    return {
        "used": used,
        "remaining": remaining,
        "limit": _LIMIT,
        "pct_used": round(used / _LIMIT * 100, 1),
        "searches_left": remaining // _TOKENS_PER_SEARCH,
        "resets_in": f"{hours}h {minutes}m",
    }
