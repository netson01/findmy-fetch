"""Find My agent v2: Mac CoreADI (machoadi) anisette on this x86_64 host (no iPhone).

Uses FindMy.py PR#279 + os-findmy-e machoadi + iTunes CoreADI 4.19.
Apple session stays in account.json. Private keys stay in KEYS_DIR.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
ACCOUNT = ROOT / "account.json"
PROV = ROOT / "prov_data.json"
ALIGN = ROOT / "alignment.json"
LOCK = ROOT / ".agent.lock"
DEFAULT_BINARY = ROOT / "bin" / "CoreADI.x86_64"
DEFAULT_STATE = ROOT / "state" / "macadi"


def data_root() -> Path:
    raw = os.environ.get("FINDMY_WORKDIR")
    return Path(raw).resolve() if raw else ROOT


def refresh_paths() -> None:
    """Point session files at FINDMY_WORKDIR when the agent runs on Render."""
    global ACCOUNT, PROV, ALIGN, LOCK, DEFAULT_STATE
    base = data_root()
    ACCOUNT = base / "account.json"
    PROV = base / "prov_data.json"
    ALIGN = base / "alignment.json"
    LOCK = base / ".agent.lock"
    DEFAULT_STATE = base / "state" / "macadi"


refresh_paths()


def load_env() -> dict[str, str]:
    refresh_paths()
    env: dict[str, str] = {}
    file = ROOT / ".env"
    if file.exists():
        for line in file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env[key.strip()] = value.strip()
    for key in (
        "API_URL",
        "FINDMY_INGEST_KEY",
        "FINDMY_KEYS",
        "FINDMY_POLL_SECONDS",
        "KEYS_DIR",
        "MACOS_ADI_BINARY",
        "MACOS_ADI_STATE",
        "COREADI_PATH",
        "FINDMY_WORKDIR",
        "STATE_URL",
        "RENDER_STATE_TOKEN",
    ):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def ensure_adi_env(env: dict[str, str]) -> Path:
    from mac_provider import ensure_coreadi_env, install_provider_hook

    binary = Path(env.get("MACOS_ADI_BINARY") or env.get("COREADI_PATH") or DEFAULT_BINARY)
    binary = binary.expanduser()
    if not binary.is_absolute():
        binary = (ROOT / binary).resolve()
    else:
        binary = binary.resolve()
    if not binary.is_file():
        raise SystemExit(
            f"missing CoreADI binary: {binary}\n"
            f"run: python3 scripts/fetch_coreadi.py"
        )
    state = Path(env.get("MACOS_ADI_STATE") or DEFAULT_STATE).expanduser()
    if not state.is_absolute():
        state = (ROOT / state).resolve()
    if not (state / "identity.json").is_file():
        raise SystemExit(
            f"missing {state / 'identity.json'}; run: python3 scripts/provision_macadi.py"
        )
    ensure_coreadi_env(binary)
    install_provider_hook()
    return binary


def acquire_lock() -> bool:
    if LOCK.exists():
        try:
            pid = int(LOCK.read_text().strip())
            os.kill(pid, 0)
            print(f"another agent is running as pid {pid}", file=sys.stderr)
            return False
        except (OSError, ValueError):
            pass
    LOCK.write_text(str(os.getpid()))
    return True


def release_lock() -> None:
    if LOCK.exists() and LOCK.read_text().strip() == str(os.getpid()):
        LOCK.unlink()


def load_account():
    from findmy import AppleAccount
    from mac_provider import install_provider_hook

    install_provider_hook()
    if not ACCOUNT.exists():
        raise SystemExit(
            f"missing {ACCOUNT.name}; run: python login.py  (Apple ID + 2FA once)"
        )
    state = json.loads(ACCOUNT.read_text())
    if PROV.exists():
        extra = json.loads(PROV.read_text())
        if isinstance(extra, dict) and extra.get("type") in ("macCoreAdi", "aniLocal"):
            state["anisette"] = extra
    return AppleAccount.from_json(state)


def save_account(account, before: str) -> str:
    state = account.to_json()
    after = json.dumps(state, sort_keys=True)
    if after != before:
        ACCOUNT.write_text(json.dumps(state, indent=2))
        os.chmod(ACCOUNT, 0o600)
    anisette = state.get("anisette")
    if anisette:
        PROV.write_text(json.dumps(anisette, indent=2))
        os.chmod(PROV, 0o600)
    return after


def keys_folder(env: dict[str, str]) -> Path:
    raw = env.get("KEYS_DIR") or str(ROOT.parent / "keys")
    folder = Path(raw)
    if not folder.is_absolute():
        folder = (ROOT / folder).resolve()
    return folder


def load_alignment() -> dict:
    if not ALIGN.exists():
        return {}
    try:
        data = json.loads(ALIGN.read_text())
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def save_alignment(accessories) -> None:
    stored = load_alignment()
    for name, accessory in accessories:
        stored[name] = {
            "alignment_index": accessory._alignment_index,
            "alignment_date": accessory._alignment_date.isoformat(),
        }
    ALIGN.write_text(json.dumps(stored, indent=2))


def load_accessories(env: dict[str, str]):
    import base64
    from datetime import datetime, timedelta, timezone

    from findmy import FindMyAccessory

    alignment = load_alignment()
    accessories = []
    folder = keys_folder(env)
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        data = json.loads(path.read_text())
        private = data.get("private_key_b64")
        skn = data.get("shared_secret_b64")
        sks = data.get("shared_secret2_b64") or data.get("secure_locations_shared_secret_b64")
        if not private or not skn or not sks:
            print(f"skip {path.name}: нет master, skn или sks", file=sys.stderr)
            continue
        name = data.get("name") or path.stem
        saved = alignment.get(name) or {}
        if saved.get("alignment_date"):
            paired_at = datetime.fromisoformat(saved["alignment_date"])
            index = int(saved.get("alignment_index") or 0)
        elif data.get("alignment_unix"):
            paired_at = datetime.fromtimestamp(int(data["alignment_unix"]), timezone.utc)
            index = int(data.get("alignment_index") or 0)
        else:
            paired_at = datetime.now(timezone.utc) - timedelta(days=180)
            index = 0
        accessories.append((
            name,
            FindMyAccessory(
                master_key=base64.b64decode(private),
                skn=base64.b64decode(skn),
                sks=base64.b64decode(sks),
                paired_at=paired_at,
                alignment_date=paired_at,
                alignment_index=index,
                name=name,
                model=data.get("model"),
                identifier=data.get("beacon_id"),
            ),
        ))
    return accessories


def beacon_index(accessory, report):
    from datetime import datetime, timedelta

    target = report.key.hashed_adv_key_bytes
    now = datetime.now().astimezone()
    high = accessory.get_max_index(now)
    low = accessory.get_min_index(now - timedelta(days=7))
    for index in range(high, low - 1, -1):
        for candidate in accessory.keys_at(index):
            if candidate.hashed_adv_key_bytes == target:
                return index
    return None


def history_for(account, accessory):
    from findmy.reports.reports import LocationReportsFetcher

    fetcher = LocationReportsFetcher(account._asyncacc)
    return account._evt_loop.run_until_complete(
        fetcher._fetch_accessory_reports(accessory, only_latest=False)
    )


INDEX_PER_WEEK = 7 * 24 * 4  # 15-minute key indices


def history_window(account, accessory, days):
    """Reports for the last `days`, in 7-day blocks.

    The library only looks 7 days back from now. Each block shifts the alignment so that
    the library's "now" maps to an index `k * 7 days` earlier; the original alignment is
    restored afterwards so it is not corrupted for the next run.
    """
    from datetime import datetime, timedelta

    now = datetime.now().astimezone()
    top_now = accessory.get_max_index(now)
    saved = (accessory._alignment_date, accessory._alignment_index)
    seen = {}
    try:
        for block in range(0, max(1, (days + 6) // 7)):
            top = top_now - block * INDEX_PER_WEEK
            accessory._alignment_date = now - timedelta(days=7)
            accessory._alignment_index = max(0, top - INDEX_PER_WEEK)
            for report in history_for(account, accessory):
                if report is None:
                    continue
                key = (report.timestamp, report.latitude, report.longitude)
                seen.setdefault(key, report)
    finally:
        accessory._alignment_date, accessory._alignment_index = saved
    reports = list(seen.values())
    print(f"отчётов за {days} дн.: {len(reports)}")
    return reports


def collect(account, name, accessory, days=7):
    from datetime import datetime, timedelta, timezone

    if name in load_alignment():
        reports = history_window(account, accessory, days)
        print(f"{name}: отчётов {len(reports)}")
        return reports
    now = datetime.now(timezone.utc)
    step = 600
    span = INDEX_PER_WEEK
    for top in range(180 * 96, -1, -step):
        accessory._alignment_date = now - timedelta(days=7)
        accessory._alignment_index = max(0, top - span)
        reports = history_for(account, accessory)
        print(f"{name}: окно до индекса {top}, отчётов {len(reports)}")
        if reports:
            # alignment is now near the data; take the full requested range from here
            return history_window(account, accessory, days)
    return []


def reports_for(account, accessories, days=7):
    points = []
    found = []
    for name, accessory in accessories:
        reports = collect(account, name, accessory, days)
        kept = 0
        for report in reports:
            if report is None or not report.is_decrypted:
                continue
            status = report.status
            index = beacon_index(accessory, report)
            points.append({
                "external_id": name,
                "name": name,
                "lat": report.latitude,
                "lon": report.longitude,
                "acc": report.horizontal_accuracy,
                "tst": int(report.timestamp.timestamp()),
                "batt_status": None if status is None else str(status),
                "beacon_index": index,
                "confidence": report.confidence,
            })
            kept += 1
        if kept:
            found.append((name, accessory))
    save_alignment(found)
    return points


UPLOAD_CHUNK = 20  # server rejects more than 25 points per request (413)


def post(env: dict[str, str], points, error=None) -> None:
    url = env["API_URL"].rstrip("/") + "/internal/locations"
    headers = {"X-Ingest-Key": env["FINDMY_INGEST_KEY"], "content-type": "application/json"}
    chunks = [points[i:i + UPLOAD_CHUNK] for i in range(0, len(points), UPLOAD_CHUNK)] or [[]]
    for number, chunk in enumerate(chunks, start=1):
        last = number == len(chunks)
        response = requests.post(
            url,
            headers=headers,
            json={"points": chunk, "error": error if last else None, "history": True},
            timeout=90,
        )
        if not response.ok:
            raise RuntimeError(
                f"загрузка {number}/{len(chunks)} (точек {len(chunk)}): "
                f"HTTP {response.status_code} {response.text[:300]}"
            )
        print(f"загрузка {number}/{len(chunks)}: {response.text}", flush=True)


def once(env: dict[str, str], days: int = 7) -> dict:
    account = load_account()
    before = json.dumps(account.to_json(), sort_keys=True)
    error = None
    points = []
    try:
        points = reports_for(account, load_accessories(env), days)
        print(f"точек: {len(points)}")
    except Exception as exc:
        error = str(exc)
        print(error, file=sys.stderr)
        lowered = error.lower()
        if "401" in error or "unauthorized" in lowered or "searchparty" in lowered:
            error = f"session_expired: {error}"
    finally:
        save_account(account, before)
        account._evt_loop.run_until_complete(account.close())
    post(env, points, error)
    return {"points": len(points), "error": error}


def main() -> int:
    env = load_env()
    for key in ("API_URL", "FINDMY_INGEST_KEY"):
        if not env.get(key):
            raise SystemExit(f"missing {key} in .env")
    binary = ensure_adi_env(env)
    print(f"CoreADI: {binary}")
    days = 7
    if "--days" in sys.argv:
        days = int(sys.argv[sys.argv.index("--days") + 1])
    if not acquire_lock():
        return 1
    try:
        interval = int(env.get("FINDMY_POLL_SECONDS") or 600)
        once(env, days)
        if "--once" in sys.argv:
            return 0
        while True:
            time.sleep(interval)
            once(env, days)
    finally:
        release_lock()


if __name__ == "__main__":
    raise SystemExit(main())
