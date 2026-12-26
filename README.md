# Deal Reply Co-Pilot

A fast, clean, local Streamlit web app for managing B2B deal conversations and generating concise closing replies powered by **Groq (live auto-discovered chat model)** with **Google Gemini (`gemini-3.5-flash-lite` + live auto-discovery)** for screenshot vision and automatic fallback.

## Features

- **Crisp Light-Mode UI:** Pure white background (`#FFFFFF`), dark slate text (`#0F172A`), Deep Indigo (`#4F46E5`) primary actions, and Emerald (`#10B981`) 1-click copy/close buttons.
- **Zero-Mixup Active Client Workspace:** Sticky header showing `Name | Company | Region & Currency (USD/INR) | Stage | Next Follow-Up Date`, with per-client draft locking so replies generated for one client never leak into another.
- **Fast Client Switcher & Search:** Filter by Name, Company, or the last 4 digits of a phone number.
- **Text + Screenshot Vision Input:** Paste incoming WhatsApp/Email text OR drop a screenshot to auto-extract sender details, region, channel, and exact message via Gemini 2.5 Flash.
- **5-Part Actionable AI Output:**
  1. **Decode (1-Line Hinglish)** — real meaning & hidden objection/intent
  2. **Option A — Direct Peer Reply** (1-click Copy)
  3. **Option B — Proof-First / Soft Pivot** (1-click Copy)
  4. **Option C — Close + Payment Link** (auto-locked unless a clear buying signal exists; inserts your India/Global link from `config.json`)
  5. **Deal Update Box** — suggested stage, next follow-up date, risk flag, and **Mark as Sent & Save to History**
- **Permanent Business Brain (`business_profile.json`):** Auto-created on first run with your pricing ladder (USD/INR), Pre-Sample Filter, Remedy Guarantee, honesty/tone rules, and 10-objection playbook — fully editable inside Settings.
- **Local JSON Storage & Backup:** No database required. Export a 1-click JSON backup (`business_profile` + `active_deals`, excluding API keys) from the sidebar.

## Quick Start

1. Install dependencies (if not already installed):

   ```bash
   pip install -r requirements.txt
   ```

2. Run the app:

   ```bash
   python -m streamlit run app.py
   ```

3. Open **Settings** in the sidebar to add/update:
   - `GROQ_API_KEY` (primary fast engine — click **Refresh Available Models** to pick from your live account models)
   - `GEMINI_API_KEY` (vision + fallback — defaults to `gemini-3.5-flash-lite`, auto-discovers on 404)
   - `GROQ_MODEL` / `GEMINI_MODEL` (saved automatically to `config.json`)
   - `INDIA_PAYMENT_LINK` (UPI / Razorpay INR)
   - `GLOBAL_PAYMENT_LINK` (Wise / Razorpay USD)

## Local Data Files

All files are created automatically in the same folder as `app.py`:

| File | Purpose |
| --- | --- |
| `config.json` | Local API keys and payment links (gitignored — never hardcoded in `app.py`). |
| `business_profile.json` | Permanent Business Brain injected into every AI system prompt (editable in Settings). |
| `active_deals.json` | Active clients, metadata, follow-up dates, notes, and full `chat_history`. |

## Security Note

- Never commit `config.json` to GitHub or share it publicly.
- The sidebar **Export Backup (JSON)** button intentionally excludes `config.json` so backups are safe to archive.
