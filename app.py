"""Deal Reply Co-Pilot — Pro B2B Sales Closing Desk (Light Mode).

Run with:
    python -m streamlit run app.py
"""

from __future__ import annotations

import datetime as dt
import hmac
import html
import io
import json
import os
import re
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

import requests
import streamlit as st
import streamlit.components.v1 as components
from PIL import Image

try:
    from google import genai
    from google.genai import types as genai_types

    HAS_GOOGLE_GENAI = True
except ImportError:
    genai = None  # type: ignore[assignment]
    genai_types = None  # type: ignore[assignment]
    HAS_GOOGLE_GENAI = False


# ---------------------------------------------------------------------------
# Constants & Paths
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
BUSINESS_PROFILE_PATH = BASE_DIR / "business_profile.json"
ACTIVE_DEALS_PATH = BASE_DIR / "active_deals.json"

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

GROQ_EXCLUDED_SUBSTRINGS = (
    "whisper",
    "tts",
    "guard",
    "embed",
    "rerank",
    "moderation",
    "playai",
    "orpheus",
    "distil",
    "prompt-guard",
)
GEMINI_EXCLUDED_SUBSTRINGS = (
    "embedding",
    "embed",
    "veo",
    "imagen",
    "tts",
    "aqa",
    "bison",
    "gecko",
    "whisper",
    "robotics",
    "computer-use",
    "deep-research",
)

STAGES = [
    "New Reply",
    "Sample Requested",
    "Sample Sent",
    "Starter Pitched",
    "Closing / Link Sent",
    "Paid",
    "Retainer",
    "Ghosted",
    "Lost",
]

SAMPLE_CLOSING_STAGES = {
    "Sample Requested",
    "Sample Sent",
    "Starter Pitched",
    "Closing / Link Sent",
}
CLOSED_WON_STAGES = {"Paid", "Retainer"}

REGIONS = ["Global", "India"]
CHANNELS = ["WhatsApp", "Email"]
RISK_FLAGS = ["None", "Price", "Trust", "Call Request", "Opt-out"]

CONTEXT_CHIPS = [
    "Price Pushback",
    "Asked for Call",
    "Ghosted After Sample",
    "Clay/Apollo Objection",
    "Buying Signal",
]

CHIP_INSTRUCTIONS: dict[str, str] = {
    "Price Pushback": "Client pushed back on price — NEVER discount rate; use Downsell ($89/250 USD or ₹3,999/250 INR) or free 20-lead audit.",
    "Asked for Call": "Client asked for a call — stay on chat by default for $149-$399 unless this is their 2nd ask, $500+/mo retainer, multi-stakeholder, or repeated trust doubt.",
    "Ghosted After Sample": "Client went silent after receiving the free sample — write a calm Day 2/5/8 revival nudge with zero guilt-tripping.",
    "Clay/Apollo Objection": "Client says they already use Clay/Apollo/MillionVerifier — position as the done-for-you QA + real-site opener layer on top with exact audit_reason.",
    "Buying Signal": "Client shows a clear buying signal — if appropriate for the message, set buying_signal=true and include a direct closing Option C with payment link.",
}

DEFAULT_CONFIG: dict[str, str] = {
    "GROQ_API_KEY": "",
    "GEMINI_API_KEY": "",
    "GROQ_MODEL": "",
    "GEMINI_MODEL": DEFAULT_GEMINI_MODEL,
    "INDIA_PAYMENT_LINK": "",
    "GLOBAL_PAYMENT_LINK": "",
    "APP_PASSWORD": "",
}

CONFIG_KEYS = tuple(DEFAULT_CONFIG.keys())
SECRET_KEYS = ("GROQ_API_KEY", "GEMINI_API_KEY", "APP_PASSWORD")

DEFAULT_BUSINESS_PROFILE: dict[str, Any] = {
    "founder": "Sajid, 20, Mumbai, India.",
    "target_clients": (
        "2-15 person B2B agencies (Cold Email, Lead Gen, Appointment Setting, "
        "Outbound Recruitment/Staffing) in US, UK, UAE, Australia, Canada, "
        "Singapore, Ireland, and India."
    ),
    "service": (
        "Done-For-You B2B Lead Validation, Cleaning & AI Personalization "
        "(messy CSV -> dedupe, syntax/typo fixes, dead domains, MX/bounce-risk checks "
        "with exact `audit_reason` column + real website enrichment + short, non-robotic "
        "personalized openers -> CRM-ready CSV)."
    ),
    "entry_proof": "Free 20-lead audit & sample in 24 hours.",
    "pre_sample_filter": (
        "Before doing free work, ask for 20 rows from their REAL list + who they target "
        "+ confirm if they are open to a Starter batch if the sample looks solid."
    ),
    "pricing_ladder": {
        "rule": "1 lead = 1 input row processed.",
        "global_usd": (
            "Starter: $149 (500 leads, 48-72h, 100% upfront) | "
            "Growth Retainer: $399/mo (up to 2,000 leads/mo, cancel anytime) | "
            "Downsell (ONLY on price pushback — trim scope, never discount rate): $89 (250 leads)."
        ),
        "india_inr": (
            "Starter: ₹7,999 (500 leads) | "
            "Growth Retainer: ₹19,999/mo (up to 2,000 leads/mo) | "
            "Downsell (ONLY on price pushback — trim scope, never discount rate): ₹3,999 (250 leads)."
        ),
    },
    "remedy_guarantee": "Any row failing our listed checks is redone free within 7 days.",
    "strict_honesty_rules": (
        "NEVER invent case studies, client names, fake stats, '0% bounce' guarantees, "
        "or 'GDPR compliant' claims. Be transparent and direct."
    ),
    "tone_and_closing_rules": (
        "Max 1-3 short lines per reply. Plain text only — no pitch walls, no markdown bullets, "
        "no multiple emojis. Calm, confident peer tone. Zero 'Sir/Kindly/Hope this finds you well' "
        "for Global clients; natural polite English or light Hinglish for Indian clients. "
        "Stay on chat by default for $149-$399 deals; only offer a 10-min call if: "
        "(a) client asks for a call twice, (b) retainer is $500+/mo, "
        "(c) multiple stakeholders must approve, or (d) trust/data-security doubt repeats twice."
    ),
    "objection_playbook": [
        "1. 'How much?' in msg 1: Give clear Starter price directly + offer the free 20-lead audit to prove quality first.",
        "2. 'Send portfolio/website': Explain work is custom CSV-based, offer a free 20-lead sample on their actual list instead of generic slides.",
        "3. 'We use Clay/Apollo/MillionVerifier': Validate the stack — position as the done-for-you QA + real-site opener layer on top (saves team hours, catches messy rows with exact `audit_reason`).",
        "4. 'Our VA does this': Respect that — offer a free 20-lead side-by-side audit on their current list to compare bounce-risk catches and opener quality.",
        "5. 'Too expensive': NEVER discount rate. Trim scope using the Downsell (Global: $89 for 250 leads | India: ₹3,999 for 250 leads) or start with the free 20-lead audit.",
        "6. 'Case studies?': Never invent one. Be honest that we prove it directly on 20 rows of their own list in 24h so they judge the output themselves.",
        "7. 'Data safety/NDA/GDPR?': Never claim 'GDPR compliant'. Explain rows are only used to run their checks/enrichment, deleted after delivery on request, NDA-friendly, and they can send just 20 non-sensitive test rows first.",
        "8. Free sample request: ALWAYS apply the Pre-Sample Filter (20 rows from their REAL list + target ICP + confirm openness to a Starter batch if the sample looks solid).",
        "9. Ghosting after sample: Use calm Day 2 / Day 5 / Day 8 revival nudges referencing the specific sample delivered — zero guilt-tripping.",
        "10. 'Jump on a call' / 'Ask my partner': Default to staying on chat with a short shareable summary or free 20-row audit link/sheet. Only agree to a 10-min call if they ask twice, $500+/mo retainer, multi-stakeholder sign-off, or repeated trust/security concern.",
    ],
}


# ---------------------------------------------------------------------------
# Local JSON Storage Helpers (Atomic Writes)
# ---------------------------------------------------------------------------


def _atomic_write_json(path: Path, data: Any) -> None:
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        _atomic_write_json(path, default)
        return json.loads(json.dumps(default))
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return json.loads(json.dumps(default))


def _read_secret_value(key_name: str) -> str:
    """Safely read a key from st.secrets without crashing when secrets.toml is absent."""
    try:
        secrets_obj = st.secrets
        if key_name in secrets_obj:
            val = secrets_obj.get(key_name)
            return str(val).strip() if val is not None else ""
    except Exception:
        return ""
    return ""


def _read_local_config_file() -> dict[str, str]:
    """Read local config.json without crashing or creating files on fresh cloud containers."""
    if not CONFIG_PATH.exists():
        return {}
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {k: str(raw.get(k, "") or "").strip() for k in CONFIG_KEYS}
    except (json.JSONDecodeError, OSError):
        pass
    return {}


def get_config_source(key_name: str) -> str:
    """Return where a config value originates: 'secrets', 'env', 'local', or ''."""
    if _read_secret_value(key_name):
        return "secrets"
    if os.environ.get(key_name, "").strip():
        return "env"
    if _read_local_config_file().get(key_name, ""):
        return "local"
    return ""


def get_config_value(key_name: str, default: str = "") -> str:
    """Resolve a config key with precedence: st.secrets -> os.environ -> local config.json."""
    sec_val = _read_secret_value(key_name)
    if sec_val:
        return sec_val
    env_val = os.environ.get(key_name, "").strip()
    if env_val:
        return env_val
    local_val = _read_local_config_file().get(key_name, "")
    if local_val:
        return local_val
    return default


def load_config() -> dict[str, str]:
    local_raw = _read_local_config_file()
    cfg = dict(DEFAULT_CONFIG)
    for key in CONFIG_KEYS:
        val = (
            _read_secret_value(key)
            or os.environ.get(key, "").strip()
            or local_raw.get(key, "")
            or DEFAULT_CONFIG[key]
        )
        cfg[key] = str(val).strip()
    if not cfg.get("GEMINI_MODEL"):
        cfg["GEMINI_MODEL"] = DEFAULT_GEMINI_MODEL
    return cfg


def save_config(cfg: dict[str, str]) -> None:
    """Persist local config.json without wiping keys supplied by Cloud Secrets or local file."""
    existing_local = _read_local_config_file()
    clean: dict[str, str] = {}
    for k in CONFIG_KEYS:
        if k == "APP_PASSWORD":
            # Never persist APP_PASSWORD into local config.json from Settings UI
            if existing_local.get(k):
                clean[k] = existing_local[k]
            continue
        incoming = str(cfg.get(k, "") or "").strip()
        if k in ("GROQ_API_KEY", "GEMINI_API_KEY") and get_config_source(k) in ("secrets", "env"):
            # Preserve any existing local key rather than overwriting with secret/blank
            clean[k] = existing_local.get(k, "")
        else:
            clean[k] = incoming or (DEFAULT_GEMINI_MODEL if k == "GEMINI_MODEL" else "")
    if not clean.get("GEMINI_MODEL"):
        clean["GEMINI_MODEL"] = DEFAULT_GEMINI_MODEL
    try:
        _atomic_write_json(CONFIG_PATH, clean)
    except OSError:
        # Read-only filesystem fallback — keep working in memory
        pass


def persist_config_field(config: dict[str, str], field: str, value: str) -> None:
    """Safely persist one config field (e.g. discovered model ID) without overwriting keys."""
    val = str(value or "").strip()
    if not val:
        return
    config[field] = val
    # Do not override a field pinned via st.secrets or os.environ
    if get_config_source(field) in ("secrets", "env"):
        return
    existing_local = _read_local_config_file()
    existing_local[field] = val
    if not existing_local.get("GEMINI_MODEL"):
        existing_local["GEMINI_MODEL"] = DEFAULT_GEMINI_MODEL
    try:
        _atomic_write_json(CONFIG_PATH, existing_local)
    except OSError:
        pass


def get_effective_key(cfg: dict[str, str], key_name: str) -> str:
    resolved = get_config_value(key_name)
    if resolved:
        return resolved
    return str(cfg.get(key_name, "") or "").strip()


def load_business_profile() -> dict[str, Any]:
    raw = _read_json(BUSINESS_PROFILE_PATH, DEFAULT_BUSINESS_PROFILE)
    if not isinstance(raw, dict):
        return json.loads(json.dumps(DEFAULT_BUSINESS_PROFILE))
    merged = json.loads(json.dumps(DEFAULT_BUSINESS_PROFILE))
    merged.update(raw)
    if not isinstance(merged.get("pricing_ladder"), dict):
        merged["pricing_ladder"] = dict(DEFAULT_BUSINESS_PROFILE["pricing_ladder"])
    if not isinstance(merged.get("objection_playbook"), list):
        merged["objection_playbook"] = list(DEFAULT_BUSINESS_PROFILE["objection_playbook"])
    return merged


def save_business_profile(profile: dict[str, Any]) -> None:
    _atomic_write_json(BUSINESS_PROFILE_PATH, profile)


def extract_last4(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    return digits[-4:] if len(digits) >= 4 else digits


def clean_phone_digits(phone: str) -> str:
    return re.sub(r"\D", "", str(phone or ""))


def _now_iso() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


def _default_stage_value(region: str, stage: str) -> int:
    if stage == "Retainer":
        return 19999 if region == "India" else 399
    if stage == "Paid":
        return 7999 if region == "India" else 149
    return 0


def _default_demo_deals() -> list[dict[str, Any]]:
    today = dt.date.today()
    return [
        {
            "id": "demo-global-01",
            "name": "Alex Mercer (Demo)",
            "company": "BrightOutbound",
            "phone": "+1 415 555 4821",
            "phone_last4": "4821",
            "email": "alex@brightoutbound.io",
            "region": "Global",
            "channel": "WhatsApp",
            "stage": "Sample Requested",
            "deal_value": 0,
            "next_followup_date": (today + dt.timedelta(days=1)).isoformat(),
            "notes": "Demo lead — edit or delete anytime.",
            "chat_history": [
                {
                    "id": "msg-demo-1",
                    "timestamp": _now_iso(),
                    "direction": "incoming",
                    "channel": "WhatsApp",
                    "text": "Hey Sajid, we already use Apollo + MillionVerifier. What do you actually charge and how is this different?",
                    "option_used": "",
                    "decode_hinglish": "",
                    "engine": "",
                }
            ],
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        },
        {
            "id": "demo-india-01",
            "name": "Rohan Kulkarni (Demo)",
            "company": "LeadForge India",
            "phone": "+91 98201 17390",
            "phone_last4": "7390",
            "email": "rohan@leadforge.in",
            "region": "India",
            "channel": "WhatsApp",
            "stage": "New Reply",
            "deal_value": 0,
            "next_followup_date": today.isoformat(),
            "notes": "Demo lead — edit or delete anytime.",
            "chat_history": [
                {
                    "id": "msg-demo-2",
                    "timestamp": _now_iso(),
                    "direction": "incoming",
                    "channel": "WhatsApp",
                    "text": "Hi, share your pricing and a couple of case studies please.",
                    "option_used": "",
                    "decode_hinglish": "",
                    "engine": "",
                }
            ],
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        },
    ]


def _normalize_deal_record(d: dict[str, Any]) -> dict[str, Any]:
    d = dict(d)
    d.setdefault("id", f"c-{uuid.uuid4().hex[:8]}")
    d.setdefault("name", "Unnamed Lead")
    d.setdefault("phone", "")
    d["phone_last4"] = extract_last4(d.get("phone", ""))
    d.setdefault("email", "")
    d.setdefault("company", "")
    d.setdefault("region", "Global")
    if d["region"] not in REGIONS:
        d["region"] = "India" if "india" in str(d["region"]).lower() else "Global"
    d.setdefault("channel", "WhatsApp")
    if d["channel"] not in CHANNELS:
        d["channel"] = "Email" if "email" in str(d["channel"]).lower() else "WhatsApp"
    d.setdefault("stage", "New Reply")
    if d["stage"] not in STAGES:
        d["stage"] = "New Reply"
    try:
        d["deal_value"] = int(float(d.get("deal_value") or 0))
    except (TypeError, ValueError):
        d["deal_value"] = 0
    d.setdefault("next_followup_date", "")
    d.setdefault("notes", "")
    if not isinstance(d.get("chat_history"), list):
        d["chat_history"] = []
    d.setdefault("created_at", _now_iso())
    d.setdefault("updated_at", _now_iso())
    return d


def load_deals() -> list[dict[str, Any]]:
    # Cloud-safe fresh boot: auto-create empty list [] instead of demo clutter
    if not ACTIVE_DEALS_PATH.exists():
        try:
            _atomic_write_json(ACTIVE_DEALS_PATH, [])
        except OSError:
            pass
        return []
    try:
        raw = json.loads(ACTIVE_DEALS_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    if not isinstance(raw, list):
        return []
    return [_normalize_deal_record(d) for d in raw if isinstance(d, dict)]


def import_backup_payload(raw_bytes: bytes, mode: str = "merge") -> tuple[int, bool]:
    """Validate and restore/merge a Deal Reply Co-Pilot JSON backup.

    Returns (deals_affected, profile_updated). Never imports API keys.
    """
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise ValueError(f"Invalid JSON file: {exc}") from exc

    profile_updated = False
    incoming_profile = None
    if isinstance(parsed, dict):
        raw_deals = parsed.get("active_deals")
        if not isinstance(raw_deals, list):
            raise ValueError("JSON object must contain an `active_deals` list.")
        if isinstance(parsed.get("business_profile"), dict):
            incoming_profile = parsed["business_profile"]
    elif isinstance(parsed, list):
        raw_deals = parsed
    else:
        raise ValueError("Backup JSON must be an export object or a list of deals.")

    validated: list[dict[str, Any]] = []
    for item in raw_deals:
        if not isinstance(item, dict):
            raise ValueError("Each deal entry in `active_deals` must be a JSON object.")
        if not (item.get("name") or item.get("phone") or item.get("email")):
            raise ValueError("Each deal must include at least a `name`, `phone`, or `email`.")
        validated.append(_normalize_deal_record(item))

    if mode == "replace":
        save_deals(validated)
        count = len(validated)
    else:
        current = load_deals()
        count = 0
        for inc in validated:
            match = find_deal(current, inc.get("id"))
            if match is None:
                contact = inc.get("email") or inc.get("phone")
                match = find_existing_deal_by_contact(current, contact) if contact else None
            if match is None:
                current.append(inc)
                count += 1
            else:
                existing_msg_ids = {m.get("id") for m in match.get("chat_history", []) if m.get("id")}
                existing_sigs = {
                    (m.get("direction"), m.get("timestamp"), (m.get("text") or "").strip())
                    for m in match.get("chat_history", [])
                }
                added_msg = False
                for msg in inc.get("chat_history", []):
                    sig = (msg.get("direction"), msg.get("timestamp"), (msg.get("text") or "").strip())
                    if (msg.get("id") and msg.get("id") in existing_msg_ids) or sig in existing_sigs:
                        continue
                    match.setdefault("chat_history", []).append(msg)
                    added_msg = True
                if added_msg:
                    match["updated_at"] = max(match.get("updated_at", ""), inc.get("updated_at", ""))
                    count += 1
        save_deals(current)

    if incoming_profile is not None and mode == "replace":
        merged_prof = json.loads(json.dumps(DEFAULT_BUSINESS_PROFILE))
        merged_prof.update(incoming_profile)
        save_business_profile(merged_prof)
        profile_updated = True

    return count, profile_updated


def save_deals(deals: list[dict[str, Any]]) -> None:
    for d in deals:
        d["phone_last4"] = extract_last4(d.get("phone", ""))
    _atomic_write_json(ACTIVE_DEALS_PATH, deals)


def find_deal(deals: list[dict[str, Any]], client_id: str | None) -> dict[str, Any] | None:
    if not client_id:
        return None
    for d in deals:
        if d.get("id") == client_id:
            return d
    return None


def _name_from_email(email: str) -> tuple[str, str]:
    """Derive a clean temporary (Name, Company) pair from an email address."""
    local, domain = email.split("@", 1)
    domain_clean = domain.strip().lower()
    tokens = [t for t in re.split(r"[._\-+]+", local.strip()) if t]
    cleaned_tokens: list[str] = []
    for tok in tokens:
        base = re.sub(r"\d+$", "", tok) or tok
        cleaned_tokens.append(base.capitalize())
    name = " ".join(cleaned_tokens[:2]).strip() or local.strip().capitalize() or "Email Lead"
    return name, domain_clean


def parse_quick_contact(raw_contact: str) -> dict[str, str]:
    """Auto-detect Channel (WhatsApp/Email), Region (India/Global), Name, and Company."""
    raw = (raw_contact or "").strip()
    if not raw:
        return {
            "channel": "WhatsApp",
            "region": "Global",
            "phone": "",
            "email": "",
            "name": "",
            "company": "",
        }

    if "@" in raw:
        email = raw.lower()
        domain = email.split("@", 1)[1].strip()
        region = "India" if domain.endswith(".in") else "Global"
        name, company = _name_from_email(raw)
        return {
            "channel": "Email",
            "region": region,
            "phone": "",
            "email": email,
            "name": name,
            "company": company,
        }

    digits = clean_phone_digits(raw)
    is_india = raw.startswith("+91") or (digits.startswith("91") and 10 <= len(digits) <= 12)
    region = "India" if is_india else "Global"
    last4 = extract_last4(raw)
    name = f"Lead ••{last4}" if last4 else "New Lead"
    return {
        "channel": "WhatsApp",
        "region": region,
        "phone": raw,
        "email": "",
        "name": name,
        "company": "",
    }


def find_existing_deal_by_contact(deals: list[dict[str, Any]], raw_contact: str) -> dict[str, Any] | None:
    """Return existing deal if exact Email or Phone Number already exists (prevents duplicates)."""
    raw = (raw_contact or "").strip()
    if not raw:
        return None
    if "@" in raw:
        email_norm = raw.lower()
        for d in deals:
            if (d.get("email") or "").strip().lower() == email_norm:
                return d
        return None

    target_digits = clean_phone_digits(raw)
    raw_low = raw.lower()
    for d in deals:
        existing_phone = (d.get("phone") or "").strip()
        if not existing_phone:
            continue
        existing_digits = clean_phone_digits(existing_phone)
        if len(target_digits) >= 7 and existing_digits == target_digits:
            return d
        if existing_phone.lower() == raw_low:
            return d
    return None


def is_due_today_or_overdue(deal: dict[str, Any]) -> bool:
    if deal.get("stage") in {"Paid", "Retainer", "Lost"}:
        return False
    raw_date = (deal.get("next_followup_date") or "").strip()
    if not raw_date:
        return False
    try:
        return dt.date.fromisoformat(raw_date[:10]) <= dt.date.today()
    except ValueError:
        return False


def compute_kpis(deals: list[dict[str, Any]]) -> dict[str, Any]:
    active_count = sum(1 for d in deals if d.get("stage") != "Lost")
    due_today = sum(1 for d in deals if is_due_today_or_overdue(d))
    samples_closing = sum(1 for d in deals if d.get("stage") in SAMPLE_CLOSING_STAGES)

    rev_usd = 0
    rev_inr = 0
    for d in deals:
        if d.get("stage") in CLOSED_WON_STAGES:
            val = int(d.get("deal_value") or 0)
            if val <= 0:
                val = _default_stage_value(d.get("region", "Global"), d.get("stage", "Paid"))
            if d.get("region") == "India":
                rev_inr += val
            else:
                rev_usd += val

    return {
        "total": len(deals),
        "active": active_count,
        "due_today": due_today,
        "samples_closing": samples_closing,
        "rev_usd": rev_usd,
        "rev_inr": rev_inr,
    }


def build_backup_payload(profile: dict[str, Any], deals: list[dict[str, Any]]) -> str:
    payload = {
        "app": "Deal Reply Co-Pilot",
        "exported_at": dt.datetime.now().isoformat(timespec="seconds"),
        "note": "API keys in config.json are intentionally excluded from this backup for security.",
        "business_profile": profile,
        "active_deals": deals,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# AI Prompting & Engine Calls (Groq Primary + Gemini Vision & Fallback)
# ---------------------------------------------------------------------------


def build_system_prompt(
    profile: dict[str, Any],
    client: dict[str, Any],
    config: dict[str, str],
) -> str:
    today_str = dt.date.today().isoformat()
    region = client.get("region", "Global")
    currency = "INR (₹)" if region == "India" else "USD ($)"
    pricing_block = (
        profile.get("pricing_ladder", {}).get("india_inr", "")
        if region == "India"
        else profile.get("pricing_ladder", {}).get("global_usd", "")
    )
    payment_link = (
        config.get("INDIA_PAYMENT_LINK", "").strip()
        if region == "India"
        else config.get("GLOBAL_PAYMENT_LINK", "").strip()
    )
    link_instruction = (
        f"Configured {region} payment link to insert ONLY if buying_signal is true: {payment_link}"
        if payment_link
        else (
            f"NO {region} payment link is configured yet. If buying_signal is true, "
            f"insert the exact placeholder [ADD_{region.upper()}_PAYMENT_LINK]."
        )
    )

    playbook_lines = "\n".join(f"  - {item}" for item in profile.get("objection_playbook", []))
    channel = client.get("channel", "WhatsApp")
    if channel == "Email":
        channel_rule = (
            "CHANNEL STYLE (EMAIL): Write clean, natural peer Email replies — concise 2-4 short lines "
            "(brief greeting like 'Hi <FirstName>,', plain text, NO robotic sign-offs like "
            "'Best regards', 'Warmly', 'Looking forward to hearing from you', or 'Hope this finds you well'). "
            "End naturally with 1 clear next step and at most a bare '- Sajid'."
        )
        length_rule = "Keep every reply option (`option_a`, `option_b`, `option_c`) strictly 2-4 short lines"
        opt_a_desc = "Direct Peer Email Reply — concise 2-4 short lines, calm peer tone, no robotic sign-off, 1 concrete next step."
    else:
        channel_rule = (
            "CHANNEL STYLE (WHATSAPP): Write snappy chat-style replies — 1-3 short lines, plain text, "
            "no formal email greeting or signature, calm peer tone."
        )
        length_rule = "Keep every reply option (`option_a`, `option_b`, `option_c`) strictly 1-3 short lines"
        opt_a_desc = "Direct Peer Reply — answers clearly in 1-3 short lines with 1 concrete next step."

    return f"""You are Deal Reply Co-Pilot, Sajid's fast, sharp, zero-fluff B2B deal-closing strategist.
Today's date is {today_str}.

=== PERMANENT BUSINESS BRAIN ===
- Founder: {profile.get('founder', '')}
- Target Clients: {profile.get('target_clients', '')}
- Service: {profile.get('service', '')}
- Entry Proof: {profile.get('entry_proof', '')}
- Pre-Sample Filter (Anti-Ghosting Rule): {profile.get('pre_sample_filter', '')}
- Pricing Rule: {profile.get('pricing_ladder', {}).get('rule', '1 lead = 1 input row processed.')}
- Active Client Pricing ({region} / {currency}): {pricing_block}
- Other Region Reference:
  * Global (USD): {profile.get('pricing_ladder', {}).get('global_usd', '')}
  * India (INR): {profile.get('pricing_ladder', {}).get('india_inr', '')}
- Remedy Guarantee: {profile.get('remedy_guarantee', '')}
- STRICT HONESTY RULES: {profile.get('strict_honesty_rules', '')}
- TONE & CLOSING RULES: {profile.get('tone_and_closing_rules', '')}
- 10 OBJECTION PLAYBOOK:
{playbook_lines}

=== ACTIVE CLIENT CONTEXT (DO NOT MIX UP) ===
- Name: {client.get('name', '')}
- Company: {client.get('company', '')}
- Region & Currency: {region} ({currency})
- Channel: {channel}
- Current Stage: {client.get('stage', 'New Reply')}
- Next Follow-Up Date: {client.get('next_followup_date', 'Not set')}
- Notes: {client.get('notes', '') or 'None'}
- Payment Link Status: {link_instruction}

=== OUTPUT RULES ===
1. You MUST reply in valid JSON ONLY (no markdown fences, no commentary outside JSON).
2. {length_rule}, plain text, copy-paste ready, calm peer tone, max 1 emoji (prefer 0), zero 'Sir/Kindly/Hope this finds you well' for Global clients.
3. {channel_rule}
4. For India clients, natural polite English (or light Hinglish only if the client uses Hinglish) is great; always quote INR (₹) pricing. For Global clients, always quote USD ($) pricing.
5. `decode_hinglish`: EXACTLY 1 crisp line in plain Hinglish explaining what the client really means + their hidden objection or intent.
6. `option_a`: {opt_a_desc}
7. `option_b`: Proof-First / Soft Pivot — pushes the free 20-lead audit/sample (applying the Pre-Sample Filter: 20 rows from their real list + target ICP + confirm openness to a Starter batch if solid) OR a low-friction micro-commitment.
8. `buying_signal`: boolean. Set to `true` ONLY when there is a clear buying signal (e.g., ready to proceed/pay, asks for invoice/payment link, approves sample and wants the Starter or Retainer batch, asks "how do we start/pay?", or Sajid flagged Buying Signal). Set to `false` for general questions, objections, pricing curiosity in msg 1, sample requests, or ghosting!
9. `option_c`:
   - If `buying_signal` is `true`: write a crisp closing reply confirming the exact {region} price/scope + remedy guarantee if helpful + inserting the payment link above.
   - If `buying_signal` is `false`: set `option_c` to `""`.
10. `suggested_stage`: MUST be one of: {json.dumps(STAGES)}
11. `suggested_followup_date`: ISO date `YYYY-MM-DD` relative to {today_str} (e.g., Day 2 for active chat, Day 2/5/8 for post-sample ghosting, empty string if Paid/Lost/Opt-out).
12. `risk_flag`: MUST be one of: {json.dumps(RISK_FLAGS)}
13. `risk_reason`: Brief 4-12 word reason (or `""` if risk_flag is `None`).
14. `objection_detected`: Short tag referencing the matched playbook item (e.g. `"#3 Uses Clay/Apollo"` or `"#8 Free sample"` or `"Buying signal"` or `"General"`).

=== REQUIRED JSON SCHEMA ===
{{
  "decode_hinglish": "string",
  "objection_detected": "string",
  "option_a": "string",
  "option_b": "string",
  "buying_signal": false,
  "option_c": "string",
  "suggested_stage": "string",
  "suggested_followup_date": "YYYY-MM-DD",
  "risk_flag": "None",
  "risk_reason": "string"
}}"""


def _format_chat_history(history: list[dict[str, Any]], max_items: int = 16) -> str:
    if not history:
        return "No prior messages saved yet."
    recent = history[-max_items:]
    lines = []
    for item in recent:
        role = "CLIENT" if item.get("direction") == "incoming" else "SAJID (SENT)"
        ts = item.get("timestamp", "")
        text = str(item.get("text", "")).strip()
        if text:
            lines.append(f"[{ts}] {role}: {text}")
    return "\n".join(lines) if lines else "No prior messages saved yet."


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Model returned an empty response.")
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Could not parse valid JSON from AI response.")


def _normalize_ai_reply(
    parsed: dict[str, Any],
    client: dict[str, Any],
    config: dict[str, str],
) -> dict[str, Any]:
    stage = str(parsed.get("suggested_stage", client.get("stage", "New Reply")) or "").strip()
    if stage not in STAGES:
        stage = client.get("stage", "New Reply")
        if stage not in STAGES:
            stage = "New Reply"

    risk_flag = str(parsed.get("risk_flag", "None") or "None").strip()
    if risk_flag not in RISK_FLAGS:
        low = risk_flag.lower()
        if "price" in low or "cost" in low or "expensive" in low:
            risk_flag = "Price"
        elif "trust" in low or "data" in low or "gdpr" in low or "nda" in low:
            risk_flag = "Trust"
        elif "call" in low:
            risk_flag = "Call Request"
        elif "opt" in low or "stop" in low or "unsub" in low:
            risk_flag = "Opt-out"
        else:
            risk_flag = "None"

    followup_raw = str(parsed.get("suggested_followup_date", "") or "").strip()
    followup_date = ""
    if followup_raw:
        try:
            dt.date.fromisoformat(followup_raw[:10])
            followup_date = followup_raw[:10]
        except ValueError:
            followup_date = (dt.date.today() + dt.timedelta(days=2)).isoformat()
    elif stage not in {"Paid", "Lost"} and risk_flag != "Opt-out":
        followup_date = (dt.date.today() + dt.timedelta(days=2)).isoformat()

    buying_signal = bool(parsed.get("buying_signal", False))
    option_c = str(parsed.get("option_c", "") or "").strip() if buying_signal else ""

    region = client.get("region", "Global")
    payment_link = (
        config.get("INDIA_PAYMENT_LINK", "").strip()
        if region == "India"
        else config.get("GLOBAL_PAYMENT_LINK", "").strip()
    )
    missing_payment_link = False
    if buying_signal:
        if payment_link:
            if payment_link not in option_c:
                option_c = (option_c + "\n" + payment_link).strip() if option_c else payment_link
        else:
            missing_payment_link = True

    return {
        "decode_hinglish": str(parsed.get("decode_hinglish", "") or "").strip(),
        "objection_detected": str(parsed.get("objection_detected", "General") or "General").strip(),
        "option_a": str(parsed.get("option_a", "") or "").strip(),
        "option_b": str(parsed.get("option_b", "") or "").strip(),
        "buying_signal": buying_signal,
        "option_c": option_c,
        "missing_payment_link": missing_payment_link,
        "suggested_stage": stage,
        "suggested_followup_date": followup_date,
        "risk_flag": risk_flag,
        "risk_reason": str(parsed.get("risk_reason", "") or "").strip(),
    }


def _is_model_unavailable_error(err_text: str) -> bool:
    low = (err_text or "").lower()
    markers = (
        "404",
        "not_found",
        "not found",
        "does not exist",
        "decommissioned",
        "no longer available",
        "do not have access",
        "model_not_found",
        "model_decommissioned",
        "not supported for generatecontent",
    )
    return any(m in low for m in markers)


def _record_engine_health(provider: str, ok: bool, model: str, detail: str) -> None:
    try:
        st.session_state[f"{provider}_health"] = {
            "ok": ok,
            "model": model,
            "detail": detail,
            "checked_at": dt.datetime.now().strftime("%H:%M"),
        }
    except Exception:
        pass


def _score_groq_model(model_id: str) -> tuple[int, str]:
    low = model_id.lower()
    if "llama-4" in low or "llama-3.3" in low or "llama-3.1-70b" in low or "70b" in low:
        return (0, low)
    if "gpt-oss" in low or "qwen" in low or "deepseek" in low:
        return (1, low)
    if "llama" in low or "mixtral" in low or "gemma" in low:
        return (2, low)
    return (3, low)


def list_groq_chat_models(api_key: str, timeout: int = 10) -> list[str]:
    """Fetch live available chat models for the user's Groq API key."""
    if not api_key:
        raise RuntimeError("Missing GROQ_API_KEY.")
    headers = {"Authorization": f"Bearer {api_key}"}
    resp = requests.get(GROQ_MODELS_URL, headers=headers, timeout=timeout)
    if resp.status_code != 200:
        detail = resp.text[:240]
        try:
            detail = resp.json().get("error", {}).get("message", detail)
        except Exception:
            pass
        raise RuntimeError(f"Groq models HTTP {resp.status_code}: {detail}")
    items = resp.json().get("data", []) or []
    filtered: list[str] = []
    for item in items:
        mid = str(item.get("id", "") or "").strip()
        if not mid:
            continue
        low = mid.lower()
        if any(bad in low for bad in GROQ_EXCLUDED_SUBSTRINGS):
            continue
        if mid not in filtered:
            filtered.append(mid)
    filtered.sort(key=_score_groq_model)
    return filtered


def _score_gemini_model(model_id: str) -> tuple[int, str]:
    low = model_id.lower()
    if low == DEFAULT_GEMINI_MODEL:
        return (0, low)
    if "flash-lite" in low:
        return (1, low)
    if "flash" in low:
        return (2, low)
    if "pro" in low:
        return (3, low)
    return (4, low)


def list_gemini_models(api_key: str) -> list[str]:
    """Fetch live available generateContent models for the user's Gemini API key."""
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY.")
    if not HAS_GOOGLE_GENAI:
        raise RuntimeError("`google-genai` package is not installed. Run: pip install google-genai")
    client = genai.Client(api_key=api_key)
    filtered: list[str] = []
    for m in client.models.list():
        raw_name = str(getattr(m, "name", "") or "").strip()
        mid = raw_name.removeprefix("models/").strip()
        if not mid:
            continue
        low = mid.lower()
        if any(bad in low for bad in GEMINI_EXCLUDED_SUBSTRINGS):
            continue
        actions = (
            getattr(m, "supported_actions", None)
            or getattr(m, "supported_generation_methods", None)
            or []
        )
        if actions and not any("generatecontent" in str(a).lower() for a in actions):
            continue
        if mid not in filtered:
            filtered.append(mid)
    filtered.sort(key=_score_gemini_model)
    return filtered


def call_groq_chat(
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    timeout: int = 20,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.35,
        "max_tokens": 900,
        "response_format": {"type": "json_object"},
    }
    resp = requests.post(GROQ_API_URL, headers=headers, json=payload, timeout=timeout)
    if resp.status_code == 400 and "response_format" in resp.text:
        payload.pop("response_format", None)
        resp = requests.post(GROQ_API_URL, headers=headers, json=payload, timeout=timeout)
    if resp.status_code != 200:
        detail = resp.text[:300]
        try:
            err_json = resp.json()
            detail = err_json.get("error", {}).get("message", detail)
        except Exception:
            pass
        raise RuntimeError(f"Groq HTTP {resp.status_code} ({model_name}): {detail}")
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    return _parse_json_object(content)


def call_groq_with_autodiscovery(
    config: dict[str, str],
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    timeout: int = 20,
) -> tuple[dict[str, Any], str]:
    """Call active GROQ_MODEL; on empty or 404/access error, refresh live models & retry up to 3."""
    configured = str(config.get("GROQ_MODEL", "") or "").strip()
    tried: list[str] = []
    last_err = ""

    def _attempt(model_id: str) -> tuple[dict[str, Any], str]:
        t0 = time.perf_counter()
        raw = call_groq_chat(api_key, model_id, system_prompt, user_prompt, timeout=timeout)
        ms = int((time.perf_counter() - t0) * 1000)
        persist_config_field(config, "GROQ_MODEL", model_id)
        _record_engine_health("groq", True, model_id, f"{ms} ms")
        return raw, model_id

    if configured:
        tried.append(configured)
        try:
            return _attempt(configured)
        except Exception as exc:
            last_err = str(exc)
            if not _is_model_unavailable_error(last_err):
                _record_engine_health("groq", False, configured, last_err[:120])
                raise

    # Auto-discover live chat models from user's Groq account and retry up to 3
    try:
        live_models = list_groq_chat_models(api_key)
        try:
            st.session_state["groq_models_list"] = live_models
        except Exception:
            pass
    except Exception as list_exc:
        detail = last_err or str(list_exc)
        _record_engine_health("groq", False, configured or "auto", detail[:120])
        raise RuntimeError(f"{detail}") from list_exc

    candidates = [m for m in live_models if m not in tried][:3]
    if not candidates:
        detail = last_err or "No compatible Groq chat models returned for this API key."
        _record_engine_health("groq", False, configured or "none", detail[:120])
        raise RuntimeError(detail)

    for candidate in candidates:
        tried.append(candidate)
        try:
            return _attempt(candidate)
        except Exception as exc:
            last_err = str(exc)
            if not _is_model_unavailable_error(last_err):
                break

    _record_engine_health("groq", False, tried[-1], last_err[:120])
    raise RuntimeError(last_err)


def _call_gemini_generate_with_autodiscovery(
    config: dict[str, str],
    api_key: str,
    contents: Any,
    gen_config: Any = None,
) -> tuple[str, str]:
    """Call active GEMINI_MODEL; on 404/NOT_FOUND, retry default + live generateContent models."""
    if not HAS_GOOGLE_GENAI:
        raise RuntimeError("`google-genai` package is not installed. Run: pip install google-genai")

    configured = str(config.get("GEMINI_MODEL", "") or "").strip() or DEFAULT_GEMINI_MODEL
    client = genai.Client(api_key=api_key)
    tried: list[str] = []
    last_err = ""

    def _run_model(model_id: str) -> tuple[str, str]:
        t0 = time.perf_counter()
        if gen_config is not None:
            response = client.models.generate_content(model=model_id, contents=contents, config=gen_config)
        else:
            response = client.models.generate_content(model=model_id, contents=contents)
        ms = int((time.perf_counter() - t0) * 1000)
        persist_config_field(config, "GEMINI_MODEL", model_id)
        _record_engine_health("gemini", True, model_id, f"{ms} ms")
        return (response.text or ""), model_id

    initial_candidates = [configured]
    if DEFAULT_GEMINI_MODEL not in initial_candidates:
        initial_candidates.append(DEFAULT_GEMINI_MODEL)

    for candidate in initial_candidates:
        tried.append(candidate)
        try:
            return _run_model(candidate)
        except Exception as exc:
            last_err = f"Gemini ({candidate}): {exc}"
            if not _is_model_unavailable_error(str(exc)):
                _record_engine_health("gemini", False, candidate, str(exc)[:120])
                raise RuntimeError(last_err) from exc

    # Refresh live Gemini models and retry up to 3 remaining models
    try:
        live_models = list_gemini_models(api_key)
        try:
            st.session_state["gemini_models_list"] = live_models
        except Exception:
            pass
    except Exception as list_exc:
        _record_engine_health("gemini", False, tried[-1], str(list_exc)[:120])
        raise RuntimeError(last_err or str(list_exc)) from list_exc

    for candidate in [m for m in live_models if m not in tried][:3]:
        tried.append(candidate)
        try:
            return _run_model(candidate)
        except Exception as exc:
            last_err = f"Gemini ({candidate}): {exc}"
            if not _is_model_unavailable_error(str(exc)):
                break

    _record_engine_health("gemini", False, tried[-1], last_err[:120])
    raise RuntimeError(last_err)


def call_gemini_text(
    config: dict[str, str],
    api_key: str,
    system_prompt: str,
    user_prompt: str,
) -> tuple[dict[str, Any], str]:
    if not HAS_GOOGLE_GENAI:
        raise RuntimeError("`google-genai` package is not installed. Run: pip install google-genai")
    cfg = genai_types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=0.35,
        response_mime_type="application/json",
    )
    text, used_model = _call_gemini_generate_with_autodiscovery(config, api_key, user_prompt, cfg)
    return _parse_json_object(text), used_model


def generate_closing_replies(
    config: dict[str, str],
    profile: dict[str, Any],
    client: dict[str, Any],
    incoming_message: str,
    extra_context: str = "",
    selected_chips: list[str] | None = None,
    unsaved_outgoing_msg: str = "",
) -> dict[str, Any]:
    groq_key = get_effective_key(config, "GROQ_API_KEY")
    gemini_key = get_effective_key(config, "GEMINI_API_KEY")

    if not groq_key and not gemini_key:
        raise RuntimeError("No API key found. Add GROQ_API_KEY (and/or GEMINI_API_KEY) in Settings.")

    system_prompt = build_system_prompt(profile, client, config)
    history_block = _format_chat_history(client.get("chat_history", []))
    chip_notes = [f"- {c}: {CHIP_INSTRUCTIONS[c]}" for c in (selected_chips or []) if c in CHIP_INSTRUCTIONS]
    chip_block = "\n".join(chip_notes) if chip_notes else "None selected."
    unsaved_clean = (unsaved_outgoing_msg or "").strip()
    unsaved_block = (
        f"SAJID'S MOST RECENT SENT MESSAGE (RIGHT BEFORE CLIENT'S REPLY):\n\"\"\"\n{unsaved_clean}\n\"\"\"\n\n"
        if unsaved_clean
        else ""
    )

    user_prompt = (
        f"PREVIOUS CHAT HISTORY:\n{history_block}\n\n"
        f"{unsaved_block}"
        f"QUICK CONTEXT CHIPS TOGGLED BY SAJID:\n{chip_block}\n\n"
        f"EXTRA CONTEXT FROM SAJID: {extra_context.strip() or 'None'}\n\n"
        f"NEW INCOMING CLIENT MESSAGE:\n\"\"\"\n{incoming_message.strip()}\n\"\"\"\n\n"
        "Generate the 5-part JSON closing response strictly following the Business Brain and Tone Rules."
    )

    groq_error = ""
    if groq_key:
        t0 = time.perf_counter()
        try:
            raw, used_groq_model = call_groq_with_autodiscovery(config, groq_key, system_prompt, user_prompt)
            elapsed = time.perf_counter() - t0
            result = _normalize_ai_reply(raw, client, config)
            result["engine"] = f"Groq · {used_groq_model}"
            result["is_fallback"] = False
            result["fallback_reason"] = ""
            result["latency_sec"] = round(elapsed, 2)
            return result
        except Exception as exc:
            groq_error = str(exc)

    if gemini_key:
        t0 = time.perf_counter()
        try:
            raw, used_gemini_model = call_gemini_text(config, gemini_key, system_prompt, user_prompt)
            elapsed = time.perf_counter() - t0
            result = _normalize_ai_reply(raw, client, config)
            result["engine"] = f"Gemini Fallback · {used_gemini_model}"
            result["is_fallback"] = True
            result["fallback_reason"] = groq_error or "GROQ_API_KEY not configured"
            result["latency_sec"] = round(elapsed, 2)
            return result
        except Exception as gemini_exc:
            if groq_error:
                raise RuntimeError(
                    f"Groq failed ({groq_error}) AND Gemini fallback failed ({gemini_exc})."
                ) from gemini_exc
            raise RuntimeError(f"Gemini failed: {gemini_exc}") from gemini_exc

    raise RuntimeError(f"Groq failed ({groq_error}). Add a GEMINI_API_KEY in Settings for automatic fallback.")


def regenerate_option_a_shorter(
    config: dict[str, str],
    client: dict[str, Any],
    current_option_a: str,
) -> tuple[str, str]:
    """Tighten Option A to 1 ultra-sharp, calm, peer-tone line (Groq primary, Gemini fallback)."""
    groq_key = get_effective_key(config, "GROQ_API_KEY")
    gemini_key = get_effective_key(config, "GEMINI_API_KEY")
    if not groq_key and not gemini_key:
        raise RuntimeError("No API key found.")

    region = client.get("region", "Global")
    tone_note = (
        "No 'Sir/Kindly/Hope this finds you well'. Plain peer English."
        if region == "Global"
        else "Natural polite English (INR pricing if any)."
    )
    sys_prompt = (
        "Rewrite the sales reply below to be STRICTLY SHORTER — ideally 1 crisp sentence (max 22 words), "
        f"calm confident peer tone, keeping the core offer/next step intact. {tone_note} "
        'Return JSON ONLY: {"short_reply": "string"}'
    )
    user_prompt = f'CURRENT OPTION A:\n"""\n{current_option_a.strip()}\n"""'

    if groq_key:
        try:
            raw, used_groq_model = call_groq_with_autodiscovery(config, groq_key, sys_prompt, user_prompt, timeout=15)
            txt = str(raw.get("short_reply", "") or "").strip()
            if txt:
                return txt, f"Groq · {used_groq_model}"
        except Exception:
            pass

    if gemini_key:
        raw, used_gemini_model = call_gemini_text(config, gemini_key, sys_prompt, user_prompt)
        txt = str(raw.get("short_reply", "") or "").strip()
        if txt:
            return txt, f"Gemini Fallback · {used_gemini_model}"

    raise RuntimeError("Could not regenerate shorter reply.")


def extract_from_screenshot(
    api_key: str,
    image_bytes: bytes,
    mime_type: str,
    config: dict[str, str] | None = None,
) -> dict[str, str]:
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required for screenshot extraction. Add it in Settings.")
    if not HAS_GOOGLE_GENAI:
        raise RuntimeError("`google-genai` package is not installed. Run: pip install google-genai")

    cfg_ref = config if config is not None else load_config()

    prompt = (
        "Read this WhatsApp or Email screenshot carefully and extract the latest incoming message "
        "sent BY THE CLIENT (not Sajid's outgoing messages) along with sender metadata.\n"
        "Return JSON ONLY with this exact schema:\n"
        "{\n"
        '  "client_name": "Full name or visible contact name, else empty string",\n'
        '  "company": "Company/agency name if visible in signature, header, or email domain, else empty string",\n'
        '  "phone": "Phone number if visible, else empty string",\n'
        '  "email": "Email address if visible, else empty string",\n'
        '  "region": "India if +91, INR/Rs/₹, Indian name+city, .in domain, or Hinglish; else Global",\n'
        '  "channel": "WhatsApp or Email",\n'
        '  "incoming_message": "Exact verbatim text of the latest incoming client message(s)"\n'
        "}\n"
        "If multiple consecutive unread/incoming messages are from the client at the bottom, combine them cleanly with newlines."
    )

    image_part = genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type or "image/png")
    gen_cfg = genai_types.GenerateContentConfig(
        temperature=0.1,
        response_mime_type="application/json",
    )
    text, used_model = _call_gemini_generate_with_autodiscovery(
        cfg_ref,
        api_key,
        [image_part, prompt],
        gen_cfg,
    )
    parsed = _parse_json_object(text)

    region = str(parsed.get("region", "Global") or "Global").strip().title()
    if region not in REGIONS:
        region = "India" if "india" in region.lower() or "inr" in region.lower() else "Global"

    channel = str(parsed.get("channel", "WhatsApp") or "WhatsApp").strip()
    channel = "Email" if "email" in channel.lower() else "WhatsApp"

    return {
        "client_name": str(parsed.get("client_name", "") or "").strip(),
        "company": str(parsed.get("company", "") or "").strip(),
        "phone": str(parsed.get("phone", "") or "").strip(),
        "email": str(parsed.get("email", "") or "").strip(),
        "region": region,
        "channel": channel,
        "incoming_message": str(parsed.get("incoming_message", "") or "").strip(),
        "model_used": used_model,
    }


def ping_groq(api_key: str, model_name: str = "") -> tuple[bool, str, str]:
    """Ping Groq with the selected model; returns (ok, model_name, message)."""
    if not api_key:
        _record_engine_health("groq", False, "no-key", "Missing GROQ_API_KEY")
        return False, "", "Missing GROQ_API_KEY."
    active_model = (model_name or "").strip()
    if not active_model:
        try:
            models = list_groq_chat_models(api_key)
            if not models:
                msg = "No compatible Groq chat models returned for this API key."
                _record_engine_health("groq", False, "none", msg)
                return False, "", msg
            active_model = models[0]
        except Exception as exc:
            _record_engine_health("groq", False, "auto", str(exc)[:120])
            return False, "", str(exc)

    try:
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        payload = {
            "model": active_model,
            "messages": [{"role": "user", "content": "Reply with OK"}],
            "max_tokens": 5,
            "temperature": 0,
        }
        t0 = time.perf_counter()
        resp = requests.post(GROQ_API_URL, headers=headers, json=payload, timeout=15)
        ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code == 200:
            _record_engine_health("groq", True, active_model, f"{ms} ms")
            return True, active_model, f"Connected · {active_model} ({ms} ms)"
        detail = resp.text[:220]
        try:
            detail = resp.json().get("error", {}).get("message", detail)
        except Exception:
            pass
        msg = f"HTTP {resp.status_code}: {detail}"
        _record_engine_health("groq", False, active_model, msg[:120])
        return False, active_model, msg
    except Exception as exc:
        _record_engine_health("groq", False, active_model, str(exc)[:120])
        return False, active_model, str(exc)


def ping_gemini(api_key: str, model_name: str = "") -> tuple[bool, str, str]:
    """Ping Gemini with the selected model; returns (ok, model_name, message)."""
    if not api_key:
        _record_engine_health("gemini", False, "no-key", "Missing GEMINI_API_KEY")
        return False, "", "Missing GEMINI_API_KEY."
    if not HAS_GOOGLE_GENAI:
        return False, "", "google-genai not installed."
    active_model = (model_name or "").strip() or DEFAULT_GEMINI_MODEL
    try:
        t0 = time.perf_counter()
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(model=active_model, contents="Reply with OK")
        ms = int((time.perf_counter() - t0) * 1000)
        if resp and (resp.text or "").strip():
            _record_engine_health("gemini", True, active_model, f"{ms} ms")
            return True, active_model, f"Connected · {active_model} ({ms} ms)"
        msg = "Empty response from Gemini."
        _record_engine_health("gemini", False, active_model, msg)
        return False, active_model, msg
    except Exception as exc:
        _record_engine_health("gemini", False, active_model, str(exc)[:120])
        return False, active_model, str(exc)


# ---------------------------------------------------------------------------
# Forced Crisp Light Mode Styling & Copy Components
# ---------------------------------------------------------------------------


def inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

        :root {
            color-scheme: light !important;
            --canvas: #F8FAFC;
            --surface: #FFFFFF;
            --border: #E2E8F0;
            --text: #0F172A;
            --text-secondary: #334155;
            --text-muted: #64748B;
            --indigo: #4F46E5;
            --indigo-dark: #4338CA;
            --indigo-soft: #EEF2FF;
            --indigo-border: #C7D2FE;
            --emerald: #10B981;
            --emerald-dark: #059669;
            --emerald-soft: #ECFDF5;
            --emerald-border: #A7F3D0;
        }

        html, body, .stApp {
            background-color: #F8FAFC !important;
            color: #0F172A !important;
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
            color-scheme: light !important;
        }

        /* High-contrast text across all Streamlit primitives */
        h1, h2, h3, h4, h5, h6,
        p, span, label, li,
        div[data-testid="stMarkdownContainer"],
        div[data-testid="stWidgetLabel"] label,
        div[data-testid="stWidgetLabel"] p {
            color: #0F172A;
        }
        div[data-testid="stCaptionContainer"],
        div[data-testid="stCaptionContainer"] p {
            color: #64748B !important;
        }

        /* Chrome cleanup while preserving sidebar toggle */
        #MainMenu, footer { visibility: hidden; }
        header[data-testid="stHeader"] {
            background: rgba(248, 250, 252, 0.92) !important;
            border-bottom: 1px solid #E2E8F0;
            backdrop-filter: blur(8px);
        }

        /* Wide layout container */
        .block-container {
            padding-top: 1.25rem !important;
            padding-bottom: 2.5rem !important;
            padding-left: 1.75rem !important;
            padding-right: 1.75rem !important;
            max-width: 1480px !important;
        }

        /* Crisp white Sidebar */
        section[data-testid="stSidebar"] {
            background-color: #FFFFFF !important;
            border-right: 1px solid #E2E8F0 !important;
        }
        section[data-testid="stSidebar"] * {
            color: #0F172A;
        }
        section[data-testid="stSidebar"] .block-container {
            padding-top: 1.15rem !important;
            padding-left: 1rem !important;
            padding-right: 1rem !important;
        }

        /* Primary Indigo buttons */
        button[kind="primary"] {
            background-color: #4F46E5 !important;
            border: 1px solid #4F46E5 !important;
            color: #FFFFFF !important;
            border-radius: 9px !important;
            font-weight: 600 !important;
            transition: background-color 0.15s ease, transform 0.1s ease !important;
            box-shadow: 0 1px 2px rgba(79, 70, 229, 0.2) !important;
        }
        button[kind="primary"] * {
            color: #FFFFFF !important;
        }
        button[kind="primary"]:hover {
            background-color: #4338CA !important;
            border-color: #4338CA !important;
        }

        /* Secondary clean buttons (white + dark slate text, zero black/red) */
        button[kind="secondary"],
        div[data-testid="stPopover"] > button {
            background-color: #FFFFFF !important;
            border: 1px solid #CBD5E1 !important;
            color: #0F172A !important;
            border-radius: 9px !important;
            font-weight: 500 !important;
            transition: all 0.15s ease !important;
        }
        button[kind="secondary"] *,
        div[data-testid="stPopover"] > button * {
            color: #0F172A !important;
        }
        button[kind="secondary"]:hover,
        div[data-testid="stPopover"] > button:hover {
            border-color: #4F46E5 !important;
            background-color: #EEF2FF !important;
        }
        button[kind="secondary"]:hover *,
        div[data-testid="stPopover"] > button:hover * {
            color: #4338CA !important;
        }

        /* Download button styling */
        div[data-testid="stDownloadButton"] > button {
            background-color: #FFFFFF !important;
            border: 1px solid #10B981 !important;
            color: #047857 !important;
            border-radius: 9px !important;
            font-weight: 600 !important;
            width: 100% !important;
        }
        div[data-testid="stDownloadButton"] > button * {
            color: #047857 !important;
        }
        div[data-testid="stDownloadButton"] > button:hover {
            background-color: #ECFDF5 !important;
        }

        /* Inputs, Textareas, Selectboxes, Date pickers — crisp high contrast */
        input, textarea {
            background-color: #FFFFFF !important;
            color: #0F172A !important;
            border: 1px solid #CBD5E1 !important;
            border-radius: 9px !important;
        }
        input::placeholder, textarea::placeholder {
            color: #64748B !important;
            opacity: 1 !important;
        }
        input:focus, textarea:focus {
            border-color: #4F46E5 !important;
            box-shadow: 0 0 0 3px rgba(79, 70, 229, 0.14) !important;
        }
        div[data-baseweb="select"] > div {
            background-color: #FFFFFF !important;
            color: #0F172A !important;
            border: 1px solid #CBD5E1 !important;
            border-radius: 9px !important;
        }
        div[data-baseweb="select"] span,
        div[data-baseweb="select"] input,
        div[data-baseweb="select"] svg {
            color: #0F172A !important;
            fill: #334155 !important;
        }
        div[data-baseweb="popover"] ul,
        ul[role="listbox"] {
            background-color: #FFFFFF !important;
            border: 1px solid #E2E8F0 !important;
        }
        li[role="option"] {
            color: #0F172A !important;
            background-color: #FFFFFF !important;
        }
        li[role="option"]:hover,
        li[aria-selected="true"] {
            background-color: #EEF2FF !important;
            color: #4338CA !important;
        }

        /* Segmented Control & Pills — forced high-contrast light */
        div[data-testid="stSegmentedControl"] button,
        div[data-testid="stPills"] button {
            background-color: #FFFFFF !important;
            border: 1px solid #CBD5E1 !important;
            color: #334155 !important;
            border-radius: 8px !important;
            font-weight: 500 !important;
        }
        div[data-testid="stSegmentedControl"] button *,
        div[data-testid="stPills"] button * {
            color: #334155 !important;
        }
        div[data-testid="stSegmentedControl"] button[aria-checked="true"],
        div[data-testid="stSegmentedControl"] button[aria-pressed="true"],
        div[data-testid="stPills"] button[aria-pressed="true"],
        div[data-testid="stPills"] button[kind="pillsActive"] {
            background-color: #4F46E5 !important;
            border-color: #4F46E5 !important;
            color: #FFFFFF !important;
        }
        div[data-testid="stSegmentedControl"] button[aria-checked="true"] *,
        div[data-testid="stSegmentedControl"] button[aria-pressed="true"] *,
        div[data-testid="stPills"] button[aria-pressed="true"] *,
        div[data-testid="stPills"] button[kind="pillsActive"] * {
            color: #FFFFFF !important;
        }

        /* Tabs */
        button[data-baseweb="tab"] {
            color: #475569 !important;
            font-weight: 600 !important;
        }
        button[data-baseweb="tab"][aria-selected="true"] {
            color: #4F46E5 !important;
        }

        /* Expanders */
        div[data-testid="stExpander"] {
            background-color: #FFFFFF !important;
            border: 1px solid #E2E8F0 !important;
            border-radius: 12px !important;
        }
        div[data-testid="stExpander"] summary,
        div[data-testid="stExpander"] summary * {
            color: #0F172A !important;
        }

        /* Bordered containers become crisp white cards */
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #FFFFFF !important;
            border-color: #E2E8F0 !important;
            border-radius: 12px !important;
        }

        /* File uploader */
        div[data-testid="stFileUploader"] section {
            background-color: #FFFFFF !important;
            border: 1.5px dashed #CBD5E1 !important;
            border-radius: 12px !important;
        }
        div[data-testid="stFileUploader"] section * {
            color: #334155 !important;
        }

        /* Radio & Checkbox text */
        div[data-testid="stRadio"] label,
        div[data-testid="stRadio"] label p,
        div[data-testid="stCheckbox"] label p {
            color: #0F172A !important;
        }

        /* Brand block */
        .brand-row {
            display: flex;
            align-items: center;
            gap: 10px;
            margin-bottom: 12px;
        }
        .brand-mark {
            width: 34px;
            height: 34px;
            border-radius: 9px;
            background: #4F46E5;
            color: #FFFFFF !important;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-weight: 700;
            font-size: 16px;
            flex-shrink: 0;
        }
        .brand-title {
            font-weight: 700;
            font-size: 15.5px;
            color: #0F172A !important;
            line-height: 1.2;
        }
        .brand-sub {
            font-size: 11.5px;
            color: #64748B !important;
            line-height: 1.2;
        }

        /* Top KPI Strip Cards */
        .kpi-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 13px 16px;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
            height: 100%;
        }
        .kpi-card-amber {
            background: #FFFBEB;
            border: 1.5px solid #F59E0B;
            border-radius: 12px;
            padding: 13px 16px;
            box-shadow: 0 1px 2px rgba(245, 158, 11, 0.12);
            height: 100%;
        }
        .kpi-card-emerald {
            background: #ECFDF5;
            border: 1px solid #A7F3D0;
            border-radius: 12px;
            padding: 13px 16px;
            box-shadow: 0 1px 2px rgba(16, 185, 129, 0.08);
            height: 100%;
        }
        .kpi-label {
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #64748B !important;
            margin-bottom: 4px;
        }
        .kpi-label-amber {
            color: #92400E !important;
        }
        .kpi-label-emerald {
            color: #047857 !important;
        }
        .kpi-value {
            font-size: 22px;
            font-weight: 700;
            color: #0F172A !important;
            line-height: 1.2;
            letter-spacing: -0.02em;
        }
        .kpi-value-amber {
            color: #92400E !important;
        }
        .kpi-value-emerald {
            color: #065F46 !important;
        }
        .kpi-sub {
            font-size: 11.5px;
            color: #64748B !important;
            margin-top: 2px;
        }

        /* Client Header Card */
        .deal-header-card {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-top: 3px solid #4F46E5;
            border-radius: 12px;
            padding: 16px 18px 14px 18px;
            margin-bottom: 10px;
            box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
        }
        .deal-header-name {
            font-size: 20px;
            font-weight: 700;
            color: #0F172A !important;
            letter-spacing: -0.02em;
        }
        .deal-header-company {
            font-size: 14.5px;
            font-weight: 500;
            color: #475569 !important;
        }
        .deal-header-meta {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 10px;
            margin-top: 8px;
            font-size: 12.5px;
            color: #334155 !important;
        }

        /* Quick open links (WhatsApp / Gmail) */
        .quick-links-row {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-top: 10px;
        }
        .qlink-wa {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #10B981;
            color: #FFFFFF !important;
            text-decoration: none !important;
            font-size: 12.5px;
            font-weight: 600;
            padding: 6px 13px;
            border-radius: 8px;
            border: 1px solid #10B981;
            transition: background 0.15s ease;
        }
        .qlink-wa:hover {
            background: #059669;
            color: #FFFFFF !important;
        }
        .qlink-gmail {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #EEF2FF;
            color: #4338CA !important;
            text-decoration: none !important;
            font-size: 12.5px;
            font-weight: 600;
            padding: 6px 13px;
            border-radius: 8px;
            border: 1px solid #C7D2FE;
            transition: background 0.15s ease;
        }
        .qlink-gmail:hover {
            background: #E0E7FF;
            color: #3730A3 !important;
        }
        .qlink-disabled {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #F1F5F9;
            color: #64748B !important;
            font-size: 12px;
            font-weight: 500;
            padding: 6px 12px;
            border-radius: 8px;
            border: 1px solid #E2E8F0;
        }

        /* Pills */
        .pill {
            display: inline-flex;
            align-items: center;
            padding: 2px 9px;
            border-radius: 999px;
            font-size: 11.5px;
            font-weight: 600;
            line-height: 1.35;
            white-space: nowrap;
        }
        .pill-indigo {
            background: #EEF2FF;
            color: #4338CA !important;
            border: 1px solid #C7D2FE;
        }
        .pill-emerald {
            background: #ECFDF5;
            color: #047857 !important;
            border: 1px solid #A7F3D0;
        }
        .pill-slate {
            background: #F1F5F9;
            color: #334155 !important;
            border: 1px solid #E2E8F0;
        }
        .pill-amber {
            background: #FEF3C7;
            color: #92400E !important;
            border: 1px solid #FCD34D;
        }
        .pill-risk {
            background: #EEF2FF;
            color: #3730A3 !important;
            border: 1.5px solid #4F46E5;
        }

        /* Sidebar client meta strip */
        .client-meta-strip {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 6px;
            margin-top: -8px;
            margin-bottom: 8px;
            padding: 0 4px;
        }

        /* Decode Card */
        .decode-card {
            background: #EEF2FF;
            border: 1px solid #C7D2FE;
            border-left: 4px solid #4F46E5;
            border-radius: 12px;
            padding: 13px 16px;
            margin-bottom: 10px;
        }
        .decode-label {
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #4338CA !important;
            margin-bottom: 3px;
        }
        .decode-text {
            font-size: 14.5px;
            font-weight: 600;
            color: #0F172A !important;
            line-height: 1.45;
        }

        /* Locked Option C Card */
        .locked-card {
            background: #FFFFFF;
            border: 1px dashed #CBD5E1;
            border-radius: 12px;
            padding: 14px 16px;
            margin-bottom: 10px;
        }
        .locked-title {
            font-size: 11.5px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            color: #64748B !important;
            margin-bottom: 3px;
        }
        .locked-body {
            font-size: 13.5px;
            font-weight: 600;
            color: #475569 !important;
        }

        /* WhatsApp-style Timeline Bubbles (Right Column) */
        .chat-bubble-in {
            background: #F1F5F9;
            border: 1px solid #E2E8F0;
            border-radius: 12px 12px 12px 3px;
            padding: 9px 13px;
            margin-bottom: 9px;
            max-width: 90%;
        }
        .chat-bubble-out {
            background: #EEF2FF;
            border: 1px solid #C7D2FE;
            border-radius: 12px 12px 3px 12px;
            padding: 9px 13px;
            margin-bottom: 9px;
            margin-left: auto;
            max-width: 90%;
        }
        .chat-meta {
            font-size: 11px;
            font-weight: 600;
            color: #64748B !important;
            margin-bottom: 3px;
        }
        .chat-body {
            font-size: 13px;
            color: #0F172A !important;
            white-space: pre-wrap;
            line-height: 1.45;
        }

        /* Pricing Cheat-Sheet rows */
        .price-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 7px 0;
            border-bottom: 1px solid #F1F5F9;
            font-size: 13px;
        }
        .price-row:last-child { border-bottom: none; }
        .price-name { color: #334155 !important; font-weight: 500; }
        .price-amt { color: #0F172A !important; font-weight: 700; }
        .price-scope { color: #64748B !important; font-size: 11.5px; font-weight: 500; }

        /* Clean iframe display */
        iframe {
            border: none !important;
            display: block !important;
            background: transparent !important;
        }

        hr {
            margin: 0.75rem 0 !important;
            border-color: #E2E8F0 !important;
        }

        .section-heading {
            font-size: 14px;
            font-weight: 700;
            color: #0F172A !important;
            letter-spacing: -0.01em;
            margin-bottom: 6px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_html_widget(widget_html: str, height: int) -> None:
    if hasattr(st, "iframe"):
        st.iframe(widget_html, height=height)
    else:
        components.html(widget_html, height=height, scrolling=False)


def render_copy_reply_card(
    card_id: str,
    title: str,
    subtitle: str,
    text: str,
    accent: str = "indigo",
    badge_text: str = "",
) -> None:
    """Crisp light-mode rounded reply card with instant zero-rerun Emerald Copy button."""
    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)
    safe_body = html.escape(text).replace("\n", "<br>")
    safe_badge = html.escape(badge_text)
    js_text = json.dumps(text).replace("</", "<\\/")

    if accent == "emerald":
        border_color = "#A7F3D0"
        left_border = "#10B981"
        card_bg = "#FFFFFF"
        header_bg = "#ECFDF5"
        pill_bg = "#10B981"
        pill_color = "#FFFFFF"
    else:
        border_color = "#E2E8F0"
        left_border = "#4F46E5"
        card_bg = "#FFFFFF"
        header_bg = "#FFFFFF"
        pill_bg = "#EEF2FF"
        pill_color = "#4338CA"

    badge_html = (
        f'<span style="background:{pill_bg};color:{pill_color};padding:2px 8px;border-radius:999px;'
        f'font-size:10.5px;font-weight:700;margin-left:6px;">{safe_badge}</span>'
        if safe_badge
        else ""
    )

    explicit_lines = text.count("\n") + 1
    wrapped_lines = sum(max(1, (len(line) // 64) + 1) for line in text.splitlines() or [""])
    total_lines = max(explicit_lines, wrapped_lines)
    height = max(120, 82 + total_lines * 23)

    widget_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    background: transparent;
    color: #0F172A;
    color-scheme: light;
    padding: 2px 1px 4px 1px;
  }}
  .card {{
    background: {card_bg};
    border: 1px solid {border_color};
    border-left: 4px solid {left_border};
    border-radius: 11px;
    overflow: hidden;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
  }}
  .top {{
    background: {header_bg};
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 10px 14px 8px 14px;
    border-bottom: 1px solid #F1F5F9;
  }}
  .title-wrap {{
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 2px;
  }}
  .title {{
    font-size: 13px;
    font-weight: 700;
    color: #0F172A;
  }}
  .sub {{
    font-size: 11.5px;
    color: #64748B;
    margin-left: 6px;
  }}
  .copy-btn {{
    background: #10B981;
    color: #FFFFFF;
    border: none;
    border-radius: 7px;
    padding: 6px 13px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    white-space: nowrap;
    transition: background 0.15s ease, transform 0.1s ease;
  }}
  .copy-btn:hover {{ background: #059669; }}
  .copy-btn:active {{ transform: scale(0.97); }}
  .copy-btn.copied {{ background: #047857; }}
  .body {{
    padding: 11px 14px 13px 14px;
    font-size: 14px;
    line-height: 1.55;
    color: #0F172A;
    word-wrap: break-word;
    user-select: text;
  }}
</style>
</head>
<body>
  <div class="card">
    <div class="top">
      <div class="title-wrap">
        <span class="title">{safe_title}</span>
        {badge_html}
        <span class="sub">{safe_subtitle}</span>
      </div>
      <button id="btn-{card_id}" class="copy-btn" onclick="copyText()">
        <span id="lbl-{card_id}">Copy Reply</span>
      </button>
    </div>
    <div class="body">{safe_body}</div>
  </div>
<script>
  const REPLY_TEXT = {js_text};
  function showCopied() {{
    const btn = document.getElementById("btn-{card_id}");
    const lbl = document.getElementById("lbl-{card_id}");
    btn.classList.add("copied");
    lbl.textContent = "✓ Copied!";
    setTimeout(() => {{
      btn.classList.remove("copied");
      lbl.textContent = "Copy Reply";
    }}, 1700);
  }}
  function fallbackCopy(text) {{
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    try {{ document.execCommand("copy"); }} catch (e) {{}}
    document.body.removeChild(ta);
    showCopied();
  }}
  function copyText() {{
    if (navigator.clipboard && window.isSecureContext) {{
      navigator.clipboard.writeText(REPLY_TEXT).then(showCopied).catch(() => fallbackCopy(REPLY_TEXT));
    }} else {{
      fallbackCopy(REPLY_TEXT);
    }}
  }}
</script>
</body>
</html>"""
    _render_html_widget(widget_html, height=height)


def render_inline_copy_pair(
    widget_id: str,
    left_label: str,
    left_text: str,
    right_label: str,
    right_text: str,
    left_enabled: bool = True,
) -> None:
    """Two crisp compact zero-rerun Emerald/Indigo 1-click Copy buttons side by side."""
    js_left = json.dumps(left_text).replace("</", "<\\/")
    js_right = json.dumps(right_text).replace("</", "<\\/")
    safe_l = html.escape(left_label)
    safe_r = html.escape(right_label)
    left_cls = "btn btn-emerald" if left_enabled else "btn btn-disabled"
    left_attr = "" if left_enabled else "disabled"

    widget_html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
    background: transparent;
    color-scheme: light;
    padding: 2px 0;
  }}
  .row {{
    display: flex;
    gap: 8px;
  }}
  .btn {{
    flex: 1;
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    text-align: center;
    transition: background 0.15s ease;
    border: 1px solid transparent;
    white-space: nowrap;
  }}
  .btn-emerald {{
    background: #10B981;
    color: #FFFFFF;
  }}
  .btn-emerald:hover {{ background: #059669; }}
  .btn-indigo {{
    background: #EEF2FF;
    color: #4338CA;
    border-color: #C7D2FE;
  }}
  .btn-indigo:hover {{ background: #E0E7FF; }}
  .btn-disabled {{
    background: #F1F5F9;
    color: #64748B;
    border-color: #E2E8F0;
    cursor: not-allowed;
  }}
  .btn.copied {{
    background: #047857 !important;
    color: #FFFFFF !important;
    border-color: #047857 !important;
  }}
</style>
</head>
<body>
  <div class="row">
    <button id="l-{widget_id}" class="{left_cls}" onclick="doCopy('l-{widget_id}', LEFT_TXT, '{safe_l}')" {left_attr}>{safe_l}</button>
    <button id="r-{widget_id}" class="btn btn-indigo" onclick="doCopy('r-{widget_id}', RIGHT_TXT, '{safe_r}')">{safe_r}</button>
  </div>
<script>
  const LEFT_TXT = {js_left};
  const RIGHT_TXT = {js_right};
  function markDone(id, orig) {{
    const b = document.getElementById(id);
    b.classList.add("copied");
    b.textContent = "✓ Copied!";
    setTimeout(() => {{
      b.classList.remove("copied");
      b.textContent = orig;
    }}, 1600);
  }}
  function fbCopy(t, id, orig) {{
    const ta = document.createElement("textarea");
    ta.value = t; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.focus(); ta.select();
    try {{ document.execCommand("copy"); }} catch (e) {{}}
    document.body.removeChild(ta); markDone(id, orig);
  }}
  function doCopy(id, t, orig) {{
    if (!t) return;
    if (navigator.clipboard && window.isSecureContext) {{
      navigator.clipboard.writeText(t).then(() => markDone(id, orig)).catch(() => fbCopy(t, id, orig));
    }} else {{
      fbCopy(t, id, orig);
    }}
  }}
</script>
</body>
</html>"""
    _render_html_widget(widget_html, height=44)


# ---------------------------------------------------------------------------
# Dialogs (New Client / Edit Client)
# ---------------------------------------------------------------------------


@st.dialog("Add New Client")
def new_client_dialog(prefill: dict[str, str] | None = None) -> None:
    prefill = prefill or {}
    tab_quick, tab_full = st.tabs(["Quick Add (1-Click Reply)", "Full Details"])

    with tab_quick:
        st.caption("Paste a Phone Number or Email ID + their message. Channel, Region, and Name auto-detect instantly.")
        default_contact = prefill.get("email") or prefill.get("phone") or ""
        qa_contact = st.text_input(
            "Phone Number OR Email ID *",
            value=default_contact,
            placeholder="e.g. +91 98201 17390, +971 50 123 4567, or john@ukagency.co.uk",
            key="qa_contact_input",
        ).strip()

        if qa_contact:
            deals_preview = load_deals()
            existing_match = find_existing_deal_by_contact(deals_preview, qa_contact)
            if existing_match:
                em_region = existing_match.get("region", "Global")
                em_cur = "INR" if em_region == "India" else "USD"
                em_count = len(existing_match.get("chat_history", []))
                st.markdown(
                    f'<div style="background:#FFFBEB;border:1px solid #FCD34D;border-radius:8px;padding:7px 11px;'
                    f'font-size:12px;color:#92400E;margin-bottom:6px;">'
                    f'<strong>Existing client found:</strong> {html.escape(existing_match.get("name", ""))} '
                    f'({html.escape(existing_match.get("channel", ""))} · {em_cur} · {em_count} saved msgs). '
                    f'Will switch & reply using their history — no duplicate created.</div>',
                    unsafe_allow_html=True,
                )
            else:
                detected = parse_quick_contact(qa_contact)
                cur_tag = "INR" if detected["region"] == "India" else "USD"
                comp_part = f" · {html.escape(detected['company'])}" if detected["company"] else ""
                pill_cls = "pill-emerald" if detected["region"] == "India" else "pill-indigo"
                st.markdown(
                    f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:6px;font-size:12px;color:#475569;">'
                    f'<span class="pill {pill_cls}">{html.escape(detected["channel"])}</span>'
                    f'<span class="pill pill-slate">{html.escape(detected["region"])} ({cur_tag})</span>'
                    f'<span>Auto: <strong>{html.escape(detected["name"])}</strong>{comp_part}</span></div>',
                    unsafe_allow_html=True,
                )

        qa_pitch = st.text_area(
            "Your First DM / Pitch Sent (Optional)",
            height=80,
            placeholder="e.g. Hey, I audit messy B2B lead CSVs and write real-site openers. Open to a free 20-lead sample?",
            key="qa_pitch_input",
            help="Saved as your first outgoing message so the AI knows exact context (especially when the client only replies 'Ok').",
        )

        qa_message = st.text_area(
            "Client's Incoming Message / Email Reply *",
            height=110,
            placeholder="Paste their WhatsApp message or Email reply here...",
            key="qa_message_input",
        )

        with st.expander("Optional: Override Name / Company", expanded=False):
            oc1, oc2 = st.columns(2)
            with oc1:
                qa_name_opt = st.text_input("Name (optional)", value=prefill.get("name", ""), placeholder="Auto-filled if blank", key="qa_opt_name")
            with oc2:
                qa_comp_opt = st.text_input("Company (optional)", value=prefill.get("company", ""), placeholder="Auto-filled if blank", key="qa_opt_comp")

        if st.button("Create & Generate Reply", type="primary", width="stretch", key="qa_submit_btn"):
            if not qa_contact:
                st.error("Enter a Phone Number or Email ID.")
            elif not qa_message.strip():
                st.error("Paste the client's incoming message or email reply.")
            else:
                deals = load_deals()
                existing = find_existing_deal_by_contact(deals, qa_contact)
                pitch_clean = qa_pitch.strip()
                now_ts = _now_iso()
                if existing:
                    target_id = existing["id"]
                    if qa_name_opt.strip():
                        existing["name"] = qa_name_opt.strip()
                    if qa_comp_opt.strip():
                        existing["company"] = qa_comp_opt.strip()
                    if pitch_clean:
                        existing.setdefault("chat_history", []).append(
                            {
                                "id": f"msg-{uuid.uuid4().hex[:8]}",
                                "timestamp": now_ts,
                                "direction": "outgoing",
                                "channel": existing.get("channel", "WhatsApp"),
                                "text": pitch_clean,
                                "option_used": "First Pitch",
                                "decode_hinglish": "",
                                "engine": "",
                            }
                        )
                    existing["updated_at"] = now_ts
                    save_deals(deals)
                    st.toast(f"Existing client found — generating reply for {existing['name']}")
                else:
                    detected = parse_quick_contact(qa_contact)
                    target_id = f"c-{uuid.uuid4().hex[:8]}"
                    initial_history: list[dict[str, Any]] = []
                    if pitch_clean:
                        initial_history.append(
                            {
                                "id": f"msg-{uuid.uuid4().hex[:8]}",
                                "timestamp": now_ts,
                                "direction": "outgoing",
                                "channel": detected["channel"],
                                "text": pitch_clean,
                                "option_used": "First Pitch",
                                "decode_hinglish": "",
                                "engine": "",
                            }
                        )
                    new_client = {
                        "id": target_id,
                        "name": qa_name_opt.strip() or detected["name"],
                        "company": qa_comp_opt.strip() or detected["company"],
                        "phone": detected["phone"],
                        "phone_last4": extract_last4(detected["phone"]),
                        "email": detected["email"],
                        "region": detected["region"],
                        "channel": detected["channel"],
                        "stage": "New Reply",
                        "deal_value": 0,
                        "next_followup_date": (dt.date.today() + dt.timedelta(days=1)).isoformat(),
                        "notes": "",
                        "chat_history": initial_history,
                        "created_at": now_ts,
                        "updated_at": now_ts,
                    }
                    deals.insert(0, new_client)
                    save_deals(deals)
                    st.toast(f"Added {new_client['name']} — generating reply...")

                st.session_state["active_client_id"] = target_id
                st.session_state["page"] = "Workspace"
                st.session_state["input_mode"] = "Paste Text"
                st.session_state["last_result"] = None
                st.session_state[f"prefill_incoming_{target_id}"] = qa_message.strip()
                st.session_state["auto_generate_for"] = {
                    "client_id": target_id,
                    "incoming_message": qa_message.strip(),
                }
                # Clear quick-add inputs for the next fresh lead
                st.session_state.pop("qa_contact_input", None)
                st.session_state.pop("qa_pitch_input", None)
                st.session_state.pop("qa_message_input", None)
                st.session_state.pop("qa_opt_name", None)
                st.session_state.pop("qa_opt_comp", None)
                st.rerun()

    with tab_full:
        with st.form("new_client_form", clear_on_submit=False):
            col1, col2 = st.columns(2)
            with col1:
                name = st.text_input("Client Name *", value=prefill.get("name", ""), placeholder="e.g. Jordan Hayes")
                phone = st.text_input("Phone or Last 4 Digits", value=prefill.get("phone", ""), placeholder="e.g. +1 415 555 9042")
                region = st.selectbox(
                    "Region & Currency",
                    REGIONS,
                    index=REGIONS.index(prefill.get("region", "Global")) if prefill.get("region") in REGIONS else 0,
                )
            with col2:
                company = st.text_input("Company / Agency", value=prefill.get("company", ""), placeholder="e.g. OutboundPeak")
                email = st.text_input("Email", value=prefill.get("email", ""), placeholder="e.g. jordan@outboundpeak.com")
                channel = st.selectbox(
                    "Channel",
                    CHANNELS,
                    index=CHANNELS.index(prefill.get("channel", "WhatsApp")) if prefill.get("channel") in CHANNELS else 0,
                )

            col3, col4, col5 = st.columns(3)
            with col3:
                stage = st.selectbox("Initial Stage", STAGES, index=0)
            with col4:
                followup = st.date_input("Next Follow-Up", value=dt.date.today() + dt.timedelta(days=1))
            with col5:
                deal_value = st.number_input("Deal Value", min_value=0, value=0, step=10, help="Auto-summed when Paid/Retainer.")

            notes = st.text_area("Notes (ICP, context, objections)", height=70, placeholder="e.g. 6-person cold email agency targeting SaaS founders.")
            submitted = st.form_submit_button("Create Client", type="primary", width="stretch")

        if submitted:
            if not name.strip():
                st.error("Client Name is required.")
                return
            deals = load_deals()
            contact_check = email.strip() or phone.strip()
            existing = find_existing_deal_by_contact(deals, contact_check) if contact_check else None
            if existing:
                st.session_state["active_client_id"] = existing["id"]
                st.session_state["page"] = "Workspace"
                st.session_state["last_result"] = None
                st.toast(f"Existing client found — switched to {existing['name']}")
                st.rerun()
            new_id = f"c-{uuid.uuid4().hex[:8]}"
            new_client = {
                "id": new_id,
                "name": name.strip(),
                "company": company.strip(),
                "phone": phone.strip(),
                "phone_last4": extract_last4(phone),
                "email": email.strip(),
                "region": region,
                "channel": channel,
                "stage": stage,
                "deal_value": int(deal_value),
                "next_followup_date": followup.isoformat() if followup else "",
                "notes": notes.strip(),
                "chat_history": [],
                "created_at": _now_iso(),
                "updated_at": _now_iso(),
            }
            deals.insert(0, new_client)
            save_deals(deals)
            st.session_state["active_client_id"] = new_id
            st.session_state["page"] = "Workspace"
            st.session_state["last_result"] = None
            st.toast(f"Added {new_client['name']}")
            st.rerun()


@st.dialog("Edit Client Details")
def edit_client_dialog(client: dict[str, Any]) -> None:
    with st.form("edit_client_form", clear_on_submit=False):
        col1, col2 = st.columns(2)
        with col1:
            name = st.text_input("Client Name *", value=client.get("name", ""))
            phone = st.text_input("Phone or Last 4 Digits", value=client.get("phone", ""))
            region = st.selectbox(
                "Region & Currency",
                REGIONS,
                index=REGIONS.index(client.get("region", "Global")) if client.get("region") in REGIONS else 0,
            )
        with col2:
            company = st.text_input("Company / Agency", value=client.get("company", ""))
            email = st.text_input("Email", value=client.get("email", ""))
            channel = st.selectbox(
                "Channel",
                CHANNELS,
                index=CHANNELS.index(client.get("channel", "WhatsApp")) if client.get("channel") in CHANNELS else 0,
            )

        c3, c4 = st.columns(2)
        with c3:
            followup_default = dt.date.today()
            if client.get("next_followup_date"):
                try:
                    followup_default = dt.date.fromisoformat(client["next_followup_date"][:10])
                except ValueError:
                    pass
            followup = st.date_input("Next Follow-Up Date", value=followup_default)
        with c4:
            cur_sym = "INR (₹)" if region == "India" else "USD ($)"
            deal_value = st.number_input(
                f"Closed Deal Value ({cur_sym})",
                min_value=0,
                value=int(client.get("deal_value") or 0),
                step=10,
            )

        notes = st.text_area("Notes", value=client.get("notes", ""), height=80)
        submitted = st.form_submit_button("Save Changes", type="primary", width="stretch")

    if submitted:
        if not name.strip():
            st.error("Client Name is required.")
            return
        deals = load_deals()
        target = find_deal(deals, client["id"])
        if target:
            target["name"] = name.strip()
            target["company"] = company.strip()
            target["phone"] = phone.strip()
            target["phone_last4"] = extract_last4(phone)
            target["email"] = email.strip()
            target["region"] = region
            target["channel"] = channel
            target["deal_value"] = int(deal_value)
            target["next_followup_date"] = followup.isoformat() if followup else ""
            target["notes"] = notes.strip()
            target["updated_at"] = _now_iso()
            save_deals(deals)
            # Sync header & auto-save widgets cleanly so stale session state never reverts edits
            st.session_state.pop(f"header_stage_{client['id']}", None)
            st.session_state.pop(f"header_fu_{client['id']}", None)
            st.session_state[f"auto_notes_{client['id']}"] = notes.strip()
            st.toast("Client updated")
            st.rerun()


# ---------------------------------------------------------------------------
# Sidebar Renderer
# ---------------------------------------------------------------------------


def render_sidebar(
    config: dict[str, str],
    profile: dict[str, Any],
    deals: list[dict[str, Any]],
) -> None:
    with st.sidebar:
        st.markdown(
            """
            <div class="brand-row">
              <div class="brand-mark">D</div>
              <div>
                <div class="brand-title">Deal Reply Co-Pilot</div>
                <div class="brand-sub">Pro B2B Closing Desk</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        nav_col1, nav_col2 = st.columns(2)
        current_page = st.session_state.get("page", "Workspace")
        with nav_col1:
            if st.button(
                "Workspace",
                type="primary" if current_page == "Workspace" else "secondary",
                width="stretch",
                key="nav_workspace",
            ):
                st.session_state["page"] = "Workspace"
                st.rerun()
        with nav_col2:
            if st.button(
                "Settings",
                type="primary" if current_page == "Settings" else "secondary",
                width="stretch",
                key="nav_settings",
            ):
                st.session_state["page"] = "Settings"
                st.rerun()

        st.divider()

        if st.button("+ New Client", type="primary", width="stretch", key="btn_new_client"):
            new_client_dialog()

        search_q = st.text_input(
            "Search clients",
            value=st.session_state.get("client_search", ""),
            placeholder="Name, company, or last 4 digits...",
            label_visibility="collapsed",
            key="client_search",
        ).strip()

        filter_due = bool(st.session_state.get("filter_due_today", False))
        if filter_due:
            fc1, fc2 = st.columns([2.2, 1])
            with fc1:
                st.markdown('<span class="pill pill-amber">Filter: Due Today</span>', unsafe_allow_html=True)
            with fc2:
                if st.button("Clear", key="clear_due_filter", width="stretch"):
                    st.session_state["filter_due_today"] = False
                    st.rerun()

        q_low = search_q.lower()
        q_digits = re.sub(r"\D", "", search_q)
        filtered: list[dict[str, Any]] = []
        for d in deals:
            if filter_due and not is_due_today_or_overdue(d):
                continue
            if not q_low:
                filtered.append(d)
                continue
            name_m = q_low in d.get("name", "").lower()
            comp_m = q_low in d.get("company", "").lower()
            phone_m = bool(q_digits) and (
                q_digits in clean_phone_digits(d.get("phone", ""))
                or q_digits in d.get("phone_last4", "")
            )
            if name_m or comp_m or phone_m:
                filtered.append(d)

        filtered.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        st.caption(f"Active Clients ({len(filtered)})")

        active_id = st.session_state.get("active_client_id")
        if not filtered:
            st.info("No matching clients. Clear filter or click + New Client.")
        else:
            for d in filtered:
                is_active = d["id"] == active_id
                currency = "INR" if d.get("region") == "India" else "USD"
                due_mark = " · Due" if is_due_today_or_overdue(d) else ""
                prefix = "● " if is_active else ""
                if st.button(
                    f"{prefix}{d.get('name', 'Unnamed')}",
                    key=f"pick_{d['id']}",
                    type="primary" if is_active else "secondary",
                    width="stretch",
                ):
                    st.session_state["active_client_id"] = d["id"]
                    st.session_state["page"] = "Workspace"
                    if (
                        st.session_state.get("last_result")
                        and st.session_state["last_result"].get("client_id") != d["id"]
                    ):
                        st.session_state["last_result"] = None
                    st.rerun()

                company_txt = html.escape(d.get("company", "") or "No company")
                last4 = d.get("phone_last4", "")
                last4_txt = f" · ••{html.escape(last4)}" if last4 else ""
                stage_txt = html.escape(d.get("stage", "New Reply"))
                region_cls = "pill-emerald" if currency == "INR" else "pill-indigo"
                stage_cls = "pill-amber" if due_mark else "pill-slate"
                st.markdown(
                    f'<div class="client-meta-strip">'
                    f'<span style="font-size:11px;color:#64748B;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">'
                    f'{company_txt}{last4_txt}</span>'
                    f'<span style="display:inline-flex;gap:4px;flex-shrink:0;">'
                    f'<span class="pill {region_cls}" style="padding:1px 6px;font-size:10px;">{currency}</span>'
                    f'<span class="pill {stage_cls}" style="padding:1px 6px;font-size:10px;">{stage_txt}{due_mark}</span>'
                    f'</span></div>',
                    unsafe_allow_html=True,
                )

        st.divider()

        has_groq = bool(get_effective_key(config, "GROQ_API_KEY"))
        has_gemini = bool(get_effective_key(config, "GEMINI_API_KEY"))
        groq_h = st.session_state.get("groq_health")
        gem_h = st.session_state.get("gemini_health")
        groq_model_lbl = config.get("GROQ_MODEL", "").strip() or "auto"
        gem_model_lbl = config.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL

        def _fmt_engine_line(label: str, has_key: bool, health: dict[str, Any] | None, model_lbl: str) -> str:
            if not has_key:
                return f"○ {label}: No key"
            if isinstance(health, dict):
                m_used = health.get("model") or model_lbl
                if health.get("ok"):
                    return f"● {label}: OK · {m_used}"
                return f"▲ {label}: Failed · {m_used}"
            return f"○ {label}: Untested · {model_lbl}"

        st.caption(_fmt_engine_line("Groq", has_groq, groq_h, groq_model_lbl))
        st.caption(_fmt_engine_line("Gemini", has_gemini, gem_h, gem_model_lbl))

        backup_json = build_backup_payload(profile, deals)
        filename = f"deal_reply_backup_{dt.date.today().isoformat()}.json"
        st.download_button(
            "Export Backup (JSON)",
            data=backup_json,
            file_name=filename,
            mime="application/json",
            width="stretch",
            help="Downloads business_profile + active_deals (excludes API keys for safety).",
        )

        with st.expander("Import Backup (JSON)", expanded=False):
            imp_file = st.file_uploader(
                "Upload backup JSON",
                type=["json"],
                key="sidebar_import_backup",
                label_visibility="collapsed",
            )
            imp_mode = st.radio(
                "Restore mode",
                ["Merge", "Replace"],
                horizontal=True,
                key="sidebar_import_mode",
            )
            if st.button("Restore Backup", width="stretch", key="sidebar_restore_btn", disabled=imp_file is None):
                if imp_file is not None:
                    try:
                        count, prof_upd = import_backup_payload(imp_file.getvalue(), mode=imp_mode.lower())
                        st.session_state["last_result"] = None
                        extra = " + Business Brain" if prof_upd else ""
                        st.toast(f"Restored {count} deal(s){extra} ({imp_mode})")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Import failed: {exc}")

        if get_config_value("APP_PASSWORD"):
            if st.button("Lock Desk", width="stretch", key="sidebar_lock_btn"):
                st.session_state["authenticated"] = False
                st.rerun()


# ---------------------------------------------------------------------------
# Top KPI Strip
# ---------------------------------------------------------------------------


def render_kpi_strip(deals: list[dict[str, Any]]) -> None:
    kpis = compute_kpis(deals)
    filter_due = bool(st.session_state.get("filter_due_today", False))

    k1, k2, k3, k4 = st.columns(4, gap="medium")

    with k1:
        st.markdown(
            f"""
            <div class="kpi-card">
              <div class="kpi-label">Active Deals</div>
              <div class="kpi-value">{kpis['active']}</div>
              <div class="kpi-sub">{kpis['total']} total in pipeline</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with k2:
        card_cls = "kpi-card-amber" if kpis["due_today"] > 0 else "kpi-card"
        lbl_cls = "kpi-label kpi-label-amber" if kpis["due_today"] > 0 else "kpi-label"
        val_cls = "kpi-value kpi-value-amber" if kpis["due_today"] > 0 else "kpi-value"
        sub_txt = "Click below to focus due leads" if kpis["due_today"] > 0 else "All caught up today"
        st.markdown(
            f"""
            <div class="{card_cls}">
              <div class="{lbl_cls}">Follow-Ups Due Today</div>
              <div class="{val_cls}">{kpis['due_today']}</div>
              <div class="kpi-sub">{sub_txt}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        btn_txt = "Showing Due Today (Reset)" if filter_due else f"Filter Due Today ({kpis['due_today']})"
        if st.button(
            btn_txt,
            key="kpi_due_filter_btn",
            type="primary" if filter_due else "secondary",
            width="stretch",
        ):
            st.session_state["filter_due_today"] = not filter_due
            st.rerun()

    with k3:
        st.markdown(
            f"""
            <div class="kpi-card">
              <div class="kpi-label">Samples Out / Closing</div>
              <div class="kpi-value">{kpis['samples_closing']}</div>
              <div class="kpi-sub">Sample, Pitched & Link Sent</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with k4:
        usd_fmt = f"${kpis['rev_usd']:,}"
        inr_fmt = f"₹{kpis['rev_inr']:,}"
        st.markdown(
            f"""
            <div class="kpi-card-emerald">
              <div class="kpi-label kpi-label-emerald">Total Closed Revenue</div>
              <div class="kpi-value kpi-value-emerald">{usd_fmt}</div>
              <div class="kpi-sub" style="color:#047857 !important;font-weight:600;">+ {inr_fmt} INR (Paid & Retainer)</div>
            </div>
            """,
            unsafe_allow_html=True,
        )


# ---------------------------------------------------------------------------
# Workspace View (60% Left / 40% Right Pro Closing Desk)
# ---------------------------------------------------------------------------


def render_active_client_header(client: dict[str, Any], deals: list[dict[str, Any]]) -> None:
    region = client.get("region", "Global")
    currency = "INR (₹)" if region == "India" else "USD ($)"
    currency_pill = "pill-emerald" if region == "India" else "pill-indigo"
    company = client.get("company", "") or "No company listed"
    channel = client.get("channel", "WhatsApp")
    phone = (client.get("phone") or "").strip()
    email = (client.get("email") or "").strip()
    due_now = is_due_today_or_overdue(client)

    phone_digits = clean_phone_digits(phone)
    wa_html = (
        f'<a class="qlink-wa" href="https://wa.me/{phone_digits}" target="_blank" rel="noopener noreferrer">'
        f'Open WhatsApp ↗</a>'
        if len(phone_digits) >= 7
        else '<span class="qlink-disabled">WhatsApp: add full phone</span>'
    )
    if email:
        gmail_url = f"https://mail.google.com/mail/?view=cm&fs=1&to={urllib.parse.quote(email)}"
        gmail_html = (
            f'<a class="qlink-gmail" href="{gmail_url}" target="_blank" rel="noopener noreferrer">'
            f'Open Gmail ↗</a>'
        )
    else:
        gmail_html = '<span class="qlink-disabled">Gmail: add email</span>'

    meta_parts = []
    if phone:
        meta_parts.append(f"<span><strong>Phone:</strong> {html.escape(phone)}</span>")
    if email:
        meta_parts.append(f"<span><strong>Email:</strong> {html.escape(email)}</span>")
    if due_now:
        meta_parts.append('<span class="pill pill-amber">Follow-up Due</span>')

    st.markdown(
        f"""
        <div class="deal-header-card">
          <div style="display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:8px;">
            <div>
              <span class="deal-header-name">{html.escape(client.get('name', 'Unnamed'))}</span>
              <span class="deal-header-company"> &nbsp;|&nbsp; {html.escape(company)}</span>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
              <span class="pill {currency_pill}">{html.escape(region)} · {html.escape(currency)}</span>
              <span class="pill pill-slate">{html.escape(channel)}</span>
              <span class="pill pill-indigo">{html.escape(client.get('stage', 'New Reply'))}</span>
            </div>
          </div>
          <div class="deal-header-meta">{''.join(meta_parts)}</div>
          <div class="quick-links-row">{wa_html}{gmail_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    def _on_header_stage_change(cid: str, skey: str) -> None:
        fresh_deals = load_deals()
        target = find_deal(fresh_deals, cid)
        new_val = st.session_state.get(skey)
        if target and new_val in STAGES and new_val != target.get("stage"):
            target["stage"] = new_val
            if new_val in CLOSED_WON_STAGES and int(target.get("deal_value") or 0) == 0:
                target["deal_value"] = _default_stage_value(target.get("region", "Global"), new_val)
            target["updated_at"] = _now_iso()
            save_deals(fresh_deals)
            st.toast(f"Stage updated → {new_val}")

    def _on_header_fu_change(cid: str, skey: str) -> None:
        fresh_deals = load_deals()
        target = find_deal(fresh_deals, cid)
        new_dt = st.session_state.get(skey)
        if target and new_dt:
            target["next_followup_date"] = new_dt.isoformat()
            target["updated_at"] = _now_iso()
            save_deals(fresh_deals)
            st.toast(f"Follow-up set → {new_dt.isoformat()}")

    c_stage, c_date, c_edit, c_del = st.columns([2.2, 1.45, 0.85, 0.8])
    with c_stage:
        stage_key = f"header_stage_{client['id']}"
        st.session_state[stage_key] = client["stage"] if client.get("stage") in STAGES else STAGES[0]
        st.selectbox(
            "Stage",
            STAGES,
            key=stage_key,
            label_visibility="collapsed",
            on_change=_on_header_stage_change,
            args=(client["id"], stage_key),
        )

    with c_date:
        fu_key = f"header_fu_{client['id']}"
        fu_val = dt.date.today()
        if client.get("next_followup_date"):
            try:
                fu_val = dt.date.fromisoformat(client["next_followup_date"][:10])
            except ValueError:
                pass
        st.session_state[fu_key] = fu_val
        st.date_input(
            "Follow-up",
            key=fu_key,
            label_visibility="collapsed",
            on_change=_on_header_fu_change,
            args=(client["id"], fu_key),
        )

    with c_edit:
        if st.button("Edit", width="stretch", key=f"edit_{client['id']}"):
            edit_client_dialog(client)

    with c_del:
        with st.popover("Delete", width="stretch"):
            st.warning(f"Delete **{client.get('name')}** permanently?")
            if st.button("Confirm Delete", type="primary", width="stretch", key=f"del_confirm_{client['id']}"):
                remaining = [d for d in deals if d["id"] != client["id"]]
                save_deals(remaining)
                st.session_state["active_client_id"] = remaining[0]["id"] if remaining else None
                st.session_state["last_result"] = None
                st.toast("Client deleted")
                st.rerun()


def render_incoming_input(
    config: dict[str, str],
    profile: dict[str, Any],
    client: dict[str, Any],
    deals: list[dict[str, Any]],
) -> None:
    with st.container(border=True):
        top_l, top_r = st.columns([1.2, 1.8])
        with top_l:
            st.markdown('<div class="section-heading">Incoming Message</div>', unsafe_allow_html=True)
        with top_r:
            input_mode = st.segmented_control(
                "Input mode",
                ["Paste Text", "Screenshot Vision"],
                default=st.session_state.get("input_mode", "Paste Text"),
                label_visibility="collapsed",
                key="input_mode_ctrl",
            )
            if input_mode:
                st.session_state["input_mode"] = input_mode
        active_mode = st.session_state.get("input_mode", "Paste Text")

        msg_key = f"incoming_msg_{client['id']}"
        if msg_key not in st.session_state:
            st.session_state[msg_key] = ""

        pending_prefill_key = f"prefill_incoming_{client['id']}"
        if pending_prefill_key in st.session_state:
            st.session_state[msg_key] = st.session_state.pop(pending_prefill_key)

        if active_mode == "Screenshot Vision":
            uploaded = st.file_uploader(
                "Upload or drop a WhatsApp / Email screenshot",
                type=["png", "jpg", "jpeg", "webp"],
                key=f"uploader_{client['id']}",
            )
            if uploaded is not None:
                img_col, act_col = st.columns([1.1, 1.9])
                with img_col:
                    try:
                        preview = Image.open(io.BytesIO(uploaded.getvalue()))
                        st.image(preview, caption=uploaded.name, width="stretch")
                    except Exception:
                        st.caption(uploaded.name)
                with act_col:
                    active_gem_model = config.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
                    st.caption(
                        f"Gemini Vision (`{active_gem_model}`) extracts Client Name, Company, Phone/Email, "
                        "Region, Channel, and exact message text (auto-falls back if unavailable)."
                    )
                    if st.button("Extract from Screenshot", type="primary", width="stretch", key=f"extract_{client['id']}"):
                        gemini_key = get_effective_key(config, "GEMINI_API_KEY")
                        if not gemini_key:
                            st.error("GEMINI_API_KEY is missing. Add it in Settings first.")
                        else:
                            with st.spinner("Reading screenshot with Gemini Vision..."):
                                try:
                                    extracted = extract_from_screenshot(
                                        gemini_key,
                                        uploaded.getvalue(),
                                        uploaded.type or "image/png",
                                        config=config,
                                    )
                                    st.session_state["extracted_data"] = extracted
                                    st.toast(f"Extracted via {extracted.get('model_used', active_gem_model)}")
                                except Exception as exc:
                                    st.error(f"Extraction failed: {exc}")

            extracted = st.session_state.get("extracted_data")
            if extracted:
                with st.container(border=True):
                    st.markdown("**Extracted Details — Verify before applying**")
                    e1, e2, e3 = st.columns(3)
                    with e1:
                        ex_name = st.text_input("Client Name", value=extracted.get("client_name", ""), key="ex_name")
                        ex_region = st.selectbox(
                            "Region",
                            REGIONS,
                            index=REGIONS.index(extracted.get("region", "Global")) if extracted.get("region") in REGIONS else 0,
                            key="ex_region",
                        )
                    with e2:
                        ex_company = st.text_input("Company", value=extracted.get("company", ""), key="ex_company")
                        ex_channel = st.selectbox(
                            "Channel",
                            CHANNELS,
                            index=CHANNELS.index(extracted.get("channel", "WhatsApp")) if extracted.get("channel") in CHANNELS else 0,
                            key="ex_channel",
                        )
                    with e3:
                        ex_phone = st.text_input("Phone", value=extracted.get("phone", ""), key="ex_phone")
                        ex_email = st.text_input("Email", value=extracted.get("email", ""), key="ex_email")

                    ex_msg = st.text_area(
                        "Extracted Incoming Message",
                        value=extracted.get("incoming_message", ""),
                        height=85,
                        key="ex_msg",
                    )

                    b1, b2, b3 = st.columns([1.4, 1.6, 0.8])
                    with b1:
                        if st.button("Apply to Active Client", type="primary", width="stretch", key="apply_active"):
                            target = find_deal(deals, client["id"])
                            if target:
                                if not target.get("company") and ex_company.strip():
                                    target["company"] = ex_company.strip()
                                if not target.get("phone") and ex_phone.strip():
                                    target["phone"] = ex_phone.strip()
                                    target["phone_last4"] = extract_last4(ex_phone)
                                if not target.get("email") and ex_email.strip():
                                    target["email"] = ex_email.strip()
                                target["channel"] = ex_channel
                                target["updated_at"] = _now_iso()
                                save_deals(deals)
                            st.session_state[pending_prefill_key] = ex_msg.strip()
                            st.session_state.pop("extracted_data", None)
                            st.session_state["input_mode"] = "Paste Text"
                            st.toast(f"Filled into {client['name']}")
                            st.rerun()
                    with b2:
                        if st.button("Create & Switch to New", width="stretch", key="create_from_extract"):
                            if not ex_name.strip():
                                st.error("Enter a Client Name before creating.")
                            else:
                                new_id = f"c-{uuid.uuid4().hex[:8]}"
                                new_client = {
                                    "id": new_id,
                                    "name": ex_name.strip(),
                                    "company": ex_company.strip(),
                                    "phone": ex_phone.strip(),
                                    "phone_last4": extract_last4(ex_phone),
                                    "email": ex_email.strip(),
                                    "region": ex_region,
                                    "channel": ex_channel,
                                    "stage": "New Reply",
                                    "deal_value": 0,
                                    "next_followup_date": (dt.date.today() + dt.timedelta(days=1)).isoformat(),
                                    "notes": "Created from screenshot via Gemini Vision.",
                                    "chat_history": [],
                                    "created_at": _now_iso(),
                                    "updated_at": _now_iso(),
                                }
                                deals.insert(0, new_client)
                                save_deals(deals)
                                st.session_state["active_client_id"] = new_id
                                st.session_state[f"prefill_incoming_{new_id}"] = ex_msg.strip()
                                st.session_state["last_result"] = None
                                st.session_state.pop("extracted_data", None)
                                st.session_state["input_mode"] = "Paste Text"
                                st.toast(f"Created & switched to {new_client['name']}")
                                st.rerun()
                    with b3:
                        if st.button("Dismiss", width="stretch", key="dismiss_extract"):
                            st.session_state.pop("extracted_data", None)
                            st.rerun()

        with st.expander("Add My Unsaved Reply (Optional)", expanded=False):
            unsaved_reply = st.text_area(
                "My manual message sent outside the app",
                height=72,
                placeholder="Paste any reply/pitch you sent manually before the client replied again...",
                key=f"unsaved_sent_{client['id']}",
                label_visibility="collapsed",
            )

        incoming_text = st.text_area(
            f"Client message for {client.get('name', 'Active Client')}",
            height=105,
            placeholder=f"Paste {client.get('name', 'client')}'s WhatsApp or Email reply here...",
            key=msg_key,
            label_visibility="collapsed",
        )

        # Quick Context Chips (1-click toggles)
        st.caption("Quick Context Chips (optional — click to guide AI tone & objection angle)")
        selected_chips = st.pills(
            "Quick context",
            CONTEXT_CHIPS,
            selection_mode="multi",
            key=f"chips_{client['id']}",
            label_visibility="collapsed",
        )
        selected_chips_list = list(selected_chips) if selected_chips else []

        extra_col, btn_col = st.columns([1.85, 1.35])
        with extra_col:
            extra_context = st.text_input(
                "Optional custom hint",
                value="",
                placeholder="Optional note (e.g. asked for call twice, Day 5 post-sample)...",
                label_visibility="collapsed",
                key=f"hint_{client['id']}",
            )
        with btn_col:
            generate_clicked = st.button(
                "Generate Closing Replies",
                type="primary",
                width="stretch",
                key=f"gen_{client['id']}",
            )

        if generate_clicked:
            if not incoming_text.strip():
                st.warning("Paste a client message (or extract one from a screenshot) first.")
                return
            with st.spinner("Generating closing replies..."):
                try:
                    result = generate_closing_replies(
                        config=config,
                        profile=profile,
                        client=client,
                        incoming_message=incoming_text.strip(),
                        extra_context=extra_context,
                        selected_chips=selected_chips_list,
                        unsaved_outgoing_msg=unsaved_reply.strip(),
                    )
                    result["client_id"] = client["id"]
                    result["incoming_message"] = incoming_text.strip()
                    result["unsaved_outgoing_msg"] = unsaved_reply.strip()
                    result["chips_used"] = selected_chips_list
                    st.session_state["last_result"] = result
                    st.session_state[f"sent_choice_{client['id']}"] = "Option A — Direct Peer"
                except Exception as exc:
                    st.error(f"Could not generate replies: {exc}")


def render_ai_output_cards(
    config: dict[str, str],
    client: dict[str, Any],
    deals: list[dict[str, Any]],
) -> None:
    result = st.session_state.get("last_result")
    if not result or result.get("client_id") != client["id"]:
        return

    engine_label = html.escape(result.get("engine", ""))
    latency = result.get("latency_sec", 0)
    objection = html.escape(result.get("objection_detected", "General"))
    chips_used = result.get("chips_used") or []
    chips_html = "".join(f'<span class="pill pill-indigo">{html.escape(c)}</span>' for c in chips_used)
    engine_cls = "pill-slate" if result.get("is_fallback") else "pill-indigo"
    fallback_html = (
        '<span style="font-size:11.5px;color:#64748B;">Groq failed — Gemini fallback used</span>'
        if result.get("is_fallback")
        else ""
    )

    st.markdown(
        f'<div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;'
        f'gap:6px;margin:12px 0 8px 0;">'
        f'<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">'
        f'<span class="pill {engine_cls}">{engine_label} · {latency}s</span>'
        f'<span class="pill pill-slate">{objection}</span>'
        f'{chips_html}'
        f'</div>{fallback_html}</div>',
        unsafe_allow_html=True,
    )

    # 1. Hinglish Decode Banner
    st.markdown(
        f"""
        <div class="decode-card">
          <div class="decode-label">1. Hinglish Decode</div>
          <div class="decode-text">{html.escape(result.get('decode_hinglish', '—'))}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 2. Option A (Direct Peer) + Regenerate Shorter
    render_copy_reply_card(
        card_id=f"optA_{client['id']}",
        title="2. Option A — Direct Peer Reply",
        subtitle="1–3 lines · calm peer tone",
        text=result.get("option_a", ""),
        accent="indigo",
    )
    rs_col1, rs_col2 = st.columns([2.2, 1.1])
    with rs_col2:
        if st.button("Regenerate Shorter", width="stretch", key=f"shorten_a_{client['id']}"):
            with st.spinner("Tightening Option A..."):
                try:
                    shorter, eng = regenerate_option_a_shorter(config, client, result.get("option_a", ""))
                    result["option_a"] = shorter
                    result["engine"] = eng
                    st.session_state["last_result"] = result
                    st.toast("Option A shortened!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Could not shorten: {exc}")

    # 3. Option B (Proof-First / Pre-Sample Filter)
    render_copy_reply_card(
        card_id=f"optB_{client['id']}",
        title="3. Option B — Proof-First / Soft Pivot",
        subtitle="20-lead audit + Pre-Sample Filter",
        text=result.get("option_b", ""),
        accent="indigo",
    )

    # 4. Option C (Close + Payment Link)
    buying_signal = bool(result.get("buying_signal"))
    option_c = result.get("option_c", "").strip()
    if buying_signal and option_c:
        region = client.get("region", "Global")
        render_copy_reply_card(
            card_id=f"optC_{client['id']}",
            title="4. Option C — Close + Payment Link",
            subtitle=f"{region} link ready",
            text=option_c,
            accent="emerald",
            badge_text="Buying Signal",
        )
        if result.get("missing_payment_link"):
            key_label = "INDIA_PAYMENT_LINK" if region == "India" else "GLOBAL_PAYMENT_LINK"
            st.caption(f"Add `{key_label}` in Settings so your real payment link auto-inserts.")
    else:
        st.markdown(
            """
            <div class="locked-card">
              <div class="locked-title">4. Option C — Close + Payment Link</div>
              <div class="locked-body">No buying signal yet — do not push payment.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    # 5. Stage + Next Follow-Up + Risk Flag + Save
    with st.container(border=True):
        st.markdown('<div class="section-heading">5. Deal Update & Save Sent Reply</div>', unsafe_allow_html=True)

        risk_flag = result.get("risk_flag", "None")
        risk_reason = result.get("risk_reason", "")
        risk_cls = "pill-slate" if risk_flag == "None" else "pill-risk"
        reason_html = (
            f'<span style="font-size:12.5px;color:#475569;margin-left:6px;">{html.escape(risk_reason)}</span>'
            if risk_reason
            else ""
        )
        st.markdown(
            f'<div style="margin-bottom:10px;display:flex;align-items:center;flex-wrap:wrap;gap:6px;">'
            f'<strong style="font-size:12.5px;color:#0F172A;">Risk Flag:</strong>'
            f'<span class="pill {risk_cls}">{html.escape(risk_flag)}</span>{reason_html}</div>',
            unsafe_allow_html=True,
        )

        u1, u2, u3 = st.columns([1.4, 1.2, 1.0])
        with u1:
            sug_stage = result.get("suggested_stage", client.get("stage", "New Reply"))
            sug_idx = STAGES.index(sug_stage) if sug_stage in STAGES else 0
            chosen_stage = st.selectbox("Suggested Stage", STAGES, index=sug_idx, key=f"upd_stage_{client['id']}")
        with u2:
            default_fu = dt.date.today() + dt.timedelta(days=2)
            if result.get("suggested_followup_date"):
                try:
                    default_fu = dt.date.fromisoformat(result["suggested_followup_date"][:10])
                except ValueError:
                    pass
            chosen_fu = st.date_input("Next Follow-Up", value=default_fu, key=f"upd_fu_{client['id']}")
        with u3:
            cur_label = "₹" if client.get("region") == "India" else "$"
            default_val = int(client.get("deal_value") or 0)
            if chosen_stage in CLOSED_WON_STAGES and default_val == 0:
                default_val = _default_stage_value(client.get("region", "Global"), chosen_stage)
            chosen_val = st.number_input(
                f"Value ({cur_label})",
                min_value=0,
                value=default_val,
                step=10,
                key=f"upd_val_{client['id']}",
            )

        choice_options = ["Option A — Direct Peer", "Option B — Proof-First"]
        if buying_signal and option_c:
            choice_options.append("Option C — Close + Link")
        choice_options.append("Custom / Edited")

        chosen_option = st.radio(
            "Which reply did you send?",
            choice_options,
            horizontal=True,
            key=f"sent_choice_{client['id']}",
        )

        custom_reply = ""
        if chosen_option == "Custom / Edited":
            custom_reply = st.text_area(
                "Paste exact reply sent",
                value=result.get("option_a", ""),
                height=80,
                key=f"custom_sent_{client['id']}",
            )

        if st.button("Save Sent Reply & Update Deal", type="primary", width="stretch", key=f"save_hist_{client['id']}"):
            if chosen_option == "Option A — Direct Peer":
                sent_text, opt_tag = result.get("option_a", "").strip(), "Option A"
            elif chosen_option == "Option B — Proof-First":
                sent_text, opt_tag = result.get("option_b", "").strip(), "Option B"
            elif chosen_option == "Option C — Close + Link":
                sent_text, opt_tag = result.get("option_c", "").strip(), "Option C"
            else:
                sent_text, opt_tag = custom_reply.strip(), "Custom"

            if not sent_text:
                st.warning("Selected reply text is empty.")
                return

            target = find_deal(deals, client["id"])
            if target:
                now_ts = _now_iso()
                history_list = target.setdefault("chat_history", [])
                unsaved_prev = str(result.get("unsaved_outgoing_msg", "") or "").strip()
                if unsaved_prev:
                    history_list.append(
                        {
                            "id": f"msg-{uuid.uuid4().hex[:8]}",
                            "timestamp": now_ts,
                            "direction": "outgoing",
                            "channel": target.get("channel", "WhatsApp"),
                            "text": unsaved_prev,
                            "option_used": "Manual Sent",
                            "decode_hinglish": "",
                            "engine": "",
                        }
                    )
                history_list.append(
                    {
                        "id": f"msg-{uuid.uuid4().hex[:8]}",
                        "timestamp": now_ts,
                        "direction": "incoming",
                        "channel": target.get("channel", "WhatsApp"),
                        "text": result.get("incoming_message", ""),
                        "option_used": "",
                        "decode_hinglish": result.get("decode_hinglish", ""),
                        "engine": "",
                    }
                )
                history_list.append(
                    {
                        "id": f"msg-{uuid.uuid4().hex[:8]}",
                        "timestamp": now_ts,
                        "direction": "outgoing",
                        "channel": target.get("channel", "WhatsApp"),
                        "text": sent_text,
                        "option_used": opt_tag,
                        "decode_hinglish": "",
                        "engine": result.get("engine", ""),
                    }
                )
                target["stage"] = chosen_stage
                target["next_followup_date"] = chosen_fu.isoformat() if chosen_fu else ""
                target["deal_value"] = int(chosen_val)
                target["updated_at"] = now_ts
                save_deals(deals)

                st.session_state["last_result"] = None
                st.session_state.pop(f"incoming_msg_{client['id']}", None)
                st.session_state.pop(f"unsaved_sent_{client['id']}", None)
                st.session_state.pop(f"hint_{client['id']}", None)
                st.session_state.pop(f"header_stage_{client['id']}", None)
                st.session_state.pop(f"header_fu_{client['id']}", None)
                st.toast(f"Saved {opt_tag} · {target['name']} → {chosen_stage}")
                st.rerun()


def render_right_rail(
    config: dict[str, str],
    profile: dict[str, Any],
    client: dict[str, Any],
    deals: list[dict[str, Any]],
) -> None:
    # 1. Chat History Timeline (WhatsApp-style bubbles)
    history = client.get("chat_history", [])
    with st.container(border=True):
        st.markdown(
            f'<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">'
            f'<span class="section-heading" style="margin-bottom:0;">Chat History Timeline</span>'
            f'<span class="pill pill-slate">{len(history)} msgs</span></div>',
            unsafe_allow_html=True,
        )
        with st.container(height=320, border=False):
            if not history:
                st.caption("No saved messages yet. Generate a reply and click Save Sent Reply & Update Deal.")
            else:
                for msg in history:
                    direction = msg.get("direction", "incoming")
                    ts = html.escape(msg.get("timestamp", ""))
                    ch = html.escape(msg.get("channel", client.get("channel", "")))
                    body = html.escape(msg.get("text", ""))
                    if direction == "incoming":
                        st.markdown(
                            f'<div class="chat-bubble-in">'
                            f'<div class="chat-meta">{html.escape(client.get("name", "Client"))} · {ch} · {ts}</div>'
                            f'<div class="chat-body">{body}</div></div>',
                            unsafe_allow_html=True,
                        )
                    else:
                        opt = f" · {html.escape(msg.get('option_used', ''))}" if msg.get("option_used") else ""
                        st.markdown(
                            f'<div class="chat-bubble-out">'
                            f'<div class="chat-meta">Sajid (Sent){opt} · {ts}</div>'
                            f'<div class="chat-body">{body}</div></div>',
                            unsafe_allow_html=True,
                        )

    # 2. Quick Pricing & Offer Cheat-Sheet Card
    region = client.get("region", "Global")
    is_india = region == "India"
    badge_cls = "pill-emerald" if is_india else "pill-indigo"
    currency_tag = "India · INR (₹)" if is_india else "Global · USD ($)"
    payment_link = (
        config.get("INDIA_PAYMENT_LINK", "").strip()
        if is_india
        else config.get("GLOBAL_PAYMENT_LINK", "").strip()
    )
    remedy = profile.get("remedy_guarantee", "Any row failing our listed checks is redone free within 7 days.")

    if is_india:
        rows_html = """
          <div class="price-row"><span class="price-name">Starter Batch <span class="price-scope">(500 leads)</span></span><span class="price-amt">₹7,999</span></div>
          <div class="price-row"><span class="price-name">Growth Retainer <span class="price-scope">(2,000/mo)</span></span><span class="price-amt">₹19,999/mo</span></div>
          <div class="price-row"><span class="price-name">Downsell <span class="price-scope">(250 leads · pushback only)</span></span><span class="price-amt">₹3,999</span></div>
        """
    else:
        rows_html = """
          <div class="price-row"><span class="price-name">Starter Batch <span class="price-scope">(500 leads · 48–72h)</span></span><span class="price-amt">$149</span></div>
          <div class="price-row"><span class="price-name">Growth Retainer <span class="price-scope">(2,000/mo)</span></span><span class="price-amt">$399/mo</span></div>
          <div class="price-row"><span class="price-name">Downsell <span class="price-scope">(250 leads · pushback only)</span></span><span class="price-amt">$89</span></div>
        """

    with st.container(border=True):
        st.markdown(
            f'<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;">'
            f'<span class="section-heading" style="margin-bottom:0;">Pricing & Offer Cheat-Sheet</span>'
            f'<span class="pill {badge_cls}">{currency_tag}</span></div>'
            f'{rows_html}'
            f'<div style="margin:8px 0 8px 0;font-size:11.5px;color:#475569;">'
            f'<strong>Entry:</strong> Free 20-lead audit (24h) · <strong>Remedy:</strong> {html.escape(remedy)}'
            f'</div>',
            unsafe_allow_html=True,
        )
        pay_label = "Copy Payment Link" if payment_link else "No Link Saved"
        render_inline_copy_pair(
            widget_id=f"cs_{client['id']}",
            left_label=pay_label,
            left_text=payment_link,
            right_label="Copy Guarantee",
            right_text=remedy,
            left_enabled=bool(payment_link),
        )
        if not payment_link:
            key_name = "INDIA_PAYMENT_LINK" if is_india else "GLOBAL_PAYMENT_LINK"
            st.caption(f"Add `{key_name}` in Settings to enable 1-click link copy.")

    # 3. Auto-Saving Deal Notes Box
    note_key = f"auto_notes_{client['id']}"
    if note_key not in st.session_state:
        st.session_state[note_key] = client.get("notes", "")

    def _autosave_notes(cid: str, skey: str) -> None:
        fresh_deals = load_deals()
        t = find_deal(fresh_deals, cid)
        if t is not None:
            t["notes"] = str(st.session_state.get(skey, "") or "")
            t["updated_at"] = _now_iso()
            save_deals(fresh_deals)
            st.session_state["notes_saved_for"] = cid

    with st.container(border=True):
        st.markdown(
            '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;">'
            '<span class="section-heading" style="margin-bottom:0;">Deal Notes</span>'
            '<span style="font-size:11px;color:#047857;font-weight:600;">Auto-saves</span></div>',
            unsafe_allow_html=True,
        )
        st.text_area(
            "Deal Notes",
            height=115,
            placeholder="ICP details, partner names, sample feedback, objections...",
            label_visibility="collapsed",
            key=note_key,
            on_change=_autosave_notes,
            args=(client["id"], note_key),
        )
        if st.session_state.get("notes_saved_for") == client["id"]:
            st.caption("✓ Saved to active_deals.json")


def render_workspace_view(
    config: dict[str, str],
    profile: dict[str, Any],
    deals: list[dict[str, Any]],
) -> None:
    render_kpi_strip(deals)
    st.write("")

    if not deals:
        with st.container(border=True):
            st.markdown("### Welcome to Deal Reply Co-Pilot")
            st.write("Click **+ New Client** in the left sidebar to add your first active deal.")
        return

    active_id = st.session_state.get("active_client_id")
    client = find_deal(deals, active_id)
    if client is None:
        deals_sorted = sorted(deals, key=lambda x: x.get("updated_at", ""), reverse=True)
        client = deals_sorted[0]
        st.session_state["active_client_id"] = client["id"]

    # Handle 1-click auto-generation queued by Quick Add New Client
    auto_gen = st.session_state.pop("auto_generate_for", None)
    auto_gen_error = ""
    if auto_gen and auto_gen.get("client_id") == client["id"]:
        incoming_auto = str(auto_gen.get("incoming_message", "") or "").strip()
        if incoming_auto:
            with st.spinner(f"Generating closing replies for {client.get('name', 'client')}..."):
                try:
                    result = generate_closing_replies(
                        config=config,
                        profile=profile,
                        client=client,
                        incoming_message=incoming_auto,
                    )
                    result["client_id"] = client["id"]
                    result["incoming_message"] = incoming_auto
                    result["chips_used"] = []
                    st.session_state["last_result"] = result
                    st.session_state[f"sent_choice_{client['id']}"] = "Option A — Direct Peer"
                except Exception as exc:
                    auto_gen_error = f"Client ready, but reply generation failed: {exc}"

    # Sharp 60% Left / 40% Right wide-screen desk split
    left_col, right_col = st.columns([6, 4], gap="large")

    with left_col:
        render_active_client_header(client, deals)
        if auto_gen_error:
            st.error(auto_gen_error)
        render_incoming_input(config, profile, client, deals)
        render_ai_output_cards(config, client, deals)

    with right_col:
        render_right_rail(config, profile, client, deals)


# ---------------------------------------------------------------------------
# Settings & Business Brain View
# ---------------------------------------------------------------------------


def render_settings_view(config: dict[str, str], profile: dict[str, Any]) -> None:
    st.markdown("## Settings & Business Brain")
    st.caption("All API keys, payment links, and business rules are stored locally in JSON files next to `app.py`.")

    tab_api, tab_brain = st.tabs(["API Keys & Payment Links", "Permanent Business Brain"])

    with tab_api:
        with st.container(border=True):
            st.markdown("#### API Engine Keys")
            groq_src = get_config_source("GROQ_API_KEY")
            gem_src = get_config_source("GEMINI_API_KEY")
            if groq_src == "secrets" or gem_src == "secrets":
                st.info("One or more API keys are loaded from Cloud Secrets (`st.secrets`). Saving Settings will not overwrite them.")

            groq_in = st.text_input(
                "GROQ_API_KEY (Primary text engine — live auto-discovery)"
                + (" · Loaded from Cloud Secrets" if groq_src == "secrets" else (" · Loaded from Env" if groq_src == "env" else "")),
                value="" if groq_src in ("secrets", "env") else config.get("GROQ_API_KEY", ""),
                type="password",
                placeholder="Managed by Cloud Secrets / Env" if groq_src in ("secrets", "env") else "gsk_...",
                disabled=groq_src in ("secrets", "env"),
            )
            gemini_in = st.text_input(
                f"GEMINI_API_KEY (Vision & Fallback — default {DEFAULT_GEMINI_MODEL})"
                + (" · Loaded from Cloud Secrets" if gem_src == "secrets" else (" · Loaded from Env" if gem_src == "env" else "")),
                value="" if gem_src in ("secrets", "env") else config.get("GEMINI_API_KEY", ""),
                type="password",
                placeholder="Managed by Cloud Secrets / Env" if gem_src in ("secrets", "env") else "Google AI Studio key",
                disabled=gem_src in ("secrets", "env"),
            )

            st.divider()
            m_hdr1, m_hdr2 = st.columns([2.1, 1.1])
            with m_hdr1:
                st.markdown("#### Active AI Models (Live Auto-Discovery)")
                st.caption("Click **Refresh Available Models** to load the exact models enabled on your API keys.")
            with m_hdr2:
                if st.button("Refresh Available Models", width="stretch", key="refresh_models_btn"):
                    g_key_live = groq_in.strip() or get_effective_key(config, "GROQ_API_KEY")
                    gem_key_live = gemini_in.strip() or get_effective_key(config, "GEMINI_API_KEY")
                    msgs: list[str] = []
                    with st.spinner("Fetching live model lists from Groq & Gemini..."):
                        if g_key_live:
                            try:
                                g_models = list_groq_chat_models(g_key_live)
                                st.session_state["groq_models_list"] = g_models
                                if g_models and (not config.get("GROQ_MODEL") or config.get("GROQ_MODEL") not in g_models):
                                    persist_config_field(config, "GROQ_MODEL", g_models[0])
                                msgs.append(f"Groq: {len(g_models)} chat models loaded")
                            except Exception as exc:
                                st.error(f"Groq model refresh failed: {exc}")
                        else:
                            st.warning("GROQ_API_KEY is empty — skipped Groq refresh.")

                        if gem_key_live:
                            try:
                                gem_models = list_gemini_models(gem_key_live)
                                st.session_state["gemini_models_list"] = gem_models
                                if gem_models and config.get("GEMINI_MODEL") not in gem_models:
                                    pick = DEFAULT_GEMINI_MODEL if DEFAULT_GEMINI_MODEL in gem_models else gem_models[0]
                                    persist_config_field(config, "GEMINI_MODEL", pick)
                                msgs.append(f"Gemini: {len(gem_models)} generateContent models loaded")
                            except Exception as exc:
                                st.error(f"Gemini model refresh failed: {exc}")
                        else:
                            st.warning("GEMINI_API_KEY is empty — skipped Gemini refresh.")
                    if msgs:
                        st.success(" · ".join(msgs))

            groq_saved = config.get("GROQ_MODEL", "").strip()
            groq_choices = list(st.session_state.get("groq_models_list", []))
            if groq_saved and groq_saved not in groq_choices:
                groq_choices.insert(0, groq_saved)
            groq_dropdown_opts = ["(Auto-discover on use)"] + groq_choices
            groq_idx = groq_dropdown_opts.index(groq_saved) if groq_saved in groq_dropdown_opts else 0

            gem_saved = config.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
            gem_choices = list(st.session_state.get("gemini_models_list", []))
            for m_def in (gem_saved, DEFAULT_GEMINI_MODEL):
                if m_def and m_def not in gem_choices:
                    gem_choices.insert(0, m_def)
            gem_idx = gem_choices.index(gem_saved) if gem_saved in gem_choices else 0

            mc1, mc2 = st.columns(2)
            with mc1:
                groq_pick = st.selectbox("Groq Model", groq_dropdown_opts, index=groq_idx, key="sel_groq_model")
                groq_manual = st.text_input(
                    "Groq Model Manual Override (optional)",
                    value="",
                    placeholder="Leave blank to use dropdown selection",
                    key="override_groq_model",
                )
                selected_groq_model = groq_manual.strip() or ("" if groq_pick == "(Auto-discover on use)" else groq_pick)
            with mc2:
                gem_pick = st.selectbox("Gemini Model", gem_choices, index=gem_idx, key="sel_gemini_model")
                gem_manual = st.text_input(
                    "Gemini Model Manual Override (optional)",
                    value="",
                    placeholder=f"Leave blank to use {gem_pick}",
                    key="override_gemini_model",
                )
                selected_gemini_model = gem_manual.strip() or gem_pick

            st.divider()
            st.markdown("#### Payment Links (Auto-inserted ONLY on Buying Signal)")
            p1, p2 = st.columns(2)
            with p1:
                india_link_in = st.text_input(
                    "INDIA_PAYMENT_LINK (UPI / Razorpay INR)",
                    value=config.get("INDIA_PAYMENT_LINK", ""),
                    placeholder="https://rzp.io/l/...",
                )
            with p2:
                global_link_in = st.text_input(
                    "GLOBAL_PAYMENT_LINK (Wise / Razorpay USD)",
                    value=config.get("GLOBAL_PAYMENT_LINK", ""),
                    placeholder="https://wise.com/pay/...",
                )

            s_col, t1_col, t2_col = st.columns([1.4, 1, 1])
            with s_col:
                if st.button("Save Settings", type="primary", width="stretch", key="save_cfg"):
                    save_config(
                        {
                            "GROQ_API_KEY": groq_in.strip(),
                            "GEMINI_API_KEY": gemini_in.strip(),
                            "GROQ_MODEL": selected_groq_model,
                            "GEMINI_MODEL": selected_gemini_model or DEFAULT_GEMINI_MODEL,
                            "INDIA_PAYMENT_LINK": india_link_in.strip(),
                            "GLOBAL_PAYMENT_LINK": global_link_in.strip(),
                        }
                    )
                    st.toast("Saved config.json")
                    st.rerun()
            with t1_col:
                if st.button("Test Groq", width="stretch", key="test_groq"):
                    with st.spinner("Pinging Groq..."):
                        ok, used_m, msg = ping_groq(
                            groq_in.strip() or get_effective_key(config, "GROQ_API_KEY"),
                            selected_groq_model,
                        )
                    if ok:
                        if used_m:
                            persist_config_field(config, "GROQ_MODEL", used_m)
                        st.success(f"Groq OK · {msg}")
                    else:
                        st.error(f"Groq Failed ({used_m or 'no model'}) · {msg}")
            with t2_col:
                if st.button("Test Gemini", width="stretch", key="test_gemini"):
                    with st.spinner("Pinging Gemini..."):
                        ok, used_m, msg = ping_gemini(
                            gemini_in.strip() or get_effective_key(config, "GEMINI_API_KEY"),
                            selected_gemini_model,
                        )
                    if ok:
                        if used_m:
                            persist_config_field(config, "GEMINI_MODEL", used_m)
                        st.success(f"Gemini OK · {msg}")
                    else:
                        st.error(f"Gemini Failed ({used_m or 'no model'}) · {msg}")

        with st.container(border=True):
            st.markdown("#### Local Storage Files")
            st.code(
                f"theme config          → {BASE_DIR / '.streamlit' / 'config.toml'}\n"
                f"config.json           → {CONFIG_PATH}\n"
                f"business_profile.json → {BUSINESS_PROFILE_PATH}\n"
                f"active_deals.json     → {ACTIVE_DEALS_PATH}",
                language="text",
            )

    with tab_brain:
        with st.form("business_brain_form"):
            st.markdown("#### Permanent Business Brain (`business_profile.json`)")
            st.caption("Injected verbatim into every AI system prompt.")

            founder = st.text_input("Founder", value=profile.get("founder", ""))
            target_clients = st.text_area("Target Clients", value=profile.get("target_clients", ""), height=70)
            service = st.text_area("Service Description", value=profile.get("service", ""), height=90)
            entry_proof = st.text_input("Entry Proof", value=profile.get("entry_proof", ""))
            pre_sample_filter = st.text_area("Pre-Sample Filter (Anti-Ghosting Rule)", value=profile.get("pre_sample_filter", ""), height=70)

            pricing = profile.get("pricing_ladder", {})
            pricing_rule = st.text_input("Pricing Rule", value=pricing.get("rule", ""))
            pr1, pr2 = st.columns(2)
            with pr1:
                global_usd = st.text_area("Global Pricing (USD)", value=pricing.get("global_usd", ""), height=95)
            with pr2:
                india_inr = st.text_area("India Pricing (INR)", value=pricing.get("india_inr", ""), height=95)

            remedy = st.text_input("Remedy Guarantee", value=profile.get("remedy_guarantee", ""))
            honesty = st.text_area("Strict Honesty Rules", value=profile.get("strict_honesty_rules", ""), height=70)
            tone = st.text_area("Tone & Closing Rules", value=profile.get("tone_and_closing_rules", ""), height=100)
            playbook_text = st.text_area(
                "10 Objection Playbook (one per line)",
                value="\n".join(profile.get("objection_playbook", [])),
                height=240,
            )

            fb1, fb2 = st.columns([2, 1])
            with fb1:
                save_brain = st.form_submit_button("Save Business Brain", type="primary", width="stretch")
            with fb2:
                reset_brain = st.form_submit_button("Reset to Default", width="stretch")

        if save_brain:
            updated_profile = {
                "founder": founder.strip(),
                "target_clients": target_clients.strip(),
                "service": service.strip(),
                "entry_proof": entry_proof.strip(),
                "pre_sample_filter": pre_sample_filter.strip(),
                "pricing_ladder": {
                    "rule": pricing_rule.strip(),
                    "global_usd": global_usd.strip(),
                    "india_inr": india_inr.strip(),
                },
                "remedy_guarantee": remedy.strip(),
                "strict_honesty_rules": honesty.strip(),
                "tone_and_closing_rules": tone.strip(),
                "objection_playbook": [ln.strip() for ln in playbook_text.splitlines() if ln.strip()],
            }
            save_business_profile(updated_profile)
            st.toast("Saved business_profile.json")
            st.rerun()

        if reset_brain:
            save_business_profile(DEFAULT_BUSINESS_PROFILE)
            st.toast("Business Brain reset to default")
            st.rerun()


def render_password_gate() -> bool:
    """Optional access lock when APP_PASSWORD is set in st.secrets or os.environ."""
    expected_pw = _read_secret_value("APP_PASSWORD") or os.environ.get("APP_PASSWORD", "").strip()
    if not expected_pw:
        return True
    if st.session_state.get("authenticated") is True:
        return True

    _, mid, _ = st.columns([1.2, 1.3, 1.2])
    with mid:
        st.write("")
        st.write("")
        with st.container(border=True):
            st.markdown(
                """
                <div class="brand-row" style="justify-content:center;margin-bottom:8px;">
                  <div class="brand-mark">D</div>
                  <div>
                    <div class="brand-title">Deal Reply Co-Pilot</div>
                    <div class="brand-sub">Private Closing Desk</div>
                  </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            with st.form("app_password_gate", clear_on_submit=True):
                entered = st.text_input("Access Password", type="password", placeholder="Enter password to unlock")
                unlock = st.form_submit_button("Unlock Desk", type="primary", width="stretch")
            if unlock:
                if hmac.compare_digest(entered.encode("utf-8"), expected_pw.encode("utf-8")):
                    st.session_state["authenticated"] = True
                    st.rerun()
                else:
                    st.error("Incorrect password.")
    return False


# ---------------------------------------------------------------------------
# Entry Point
# ---------------------------------------------------------------------------


def main() -> None:
    st.set_page_config(
        page_title="Deal Reply Co-Pilot",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    inject_custom_css()

    if not render_password_gate():
        return

    config = load_config()
    profile = load_business_profile()
    deals = load_deals()

    if "page" not in st.session_state:
        st.session_state["page"] = "Workspace"
    if "active_client_id" not in st.session_state and deals:
        deals_sorted = sorted(deals, key=lambda x: x.get("updated_at", ""), reverse=True)
        st.session_state["active_client_id"] = deals_sorted[0]["id"]

    render_sidebar(config, profile, deals)

    if st.session_state["page"] == "Settings":
        render_settings_view(config, profile)
    else:
        render_workspace_view(config, profile, deals)


if __name__ == "__main__":
    main()
