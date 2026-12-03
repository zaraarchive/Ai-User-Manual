# ManualForge Studio

Smart Browser Crawler & Bilingual (**English + বাংলা**) Software User Manual Generator.

## Key Capabilities
- **Any Browser Software & Login Panel Access**:
  - Auto-detect login forms (`username`/`email` + `password`)
  - Custom CSS selectors for bespoke login screens
  - **Interactive Browser Login Mode** for 2FA, OTP, SSO, or CAPTCHA (opens a visible Chrome/Edge window, waits for you to sign in, then captures & crawls)
  - Cookie JSON & Custom HTTP Headers injection
- **Smart UI Discovery & Screenshot Annotation**:
  - Captures full-page clean screenshots + numbered callout annotated screenshots
  - Automatically explores UI tabs and safe modal dialogs (e.g. Add/Create/Filter) while guarding against destructive buttons (`Delete`, `Logout`, etc.)
  - Structural DOM deduplication
- **Bilingual English & Bangla Engine**:
  - Zero-dependency smart bilingual generator + optional Gemini Vision AI enhancement
- **Rich Filter & Export Studio**:
  - Filter by URL patterns, depth, category, search keyword, screen inclusion/reordering, language mode (`Bilingual Side-by-Side`, `Sequential`, `English Only`, `Bangla Only`), screenshot mode, writing tone, theme, and 15 granular section toggles
  - Export to **Print-Ready PDF**, **Microsoft Word (.docx)**, **Self-Contained Interactive HTML**, and **Markdown (.zip)**

## Quick Start
Run `start.bat` or:
```powershell
cd E:\ManualForge-Studio
python -m uvicorn app.main:app --host 127.0.0.1 --port 8787
```
Then open `http://127.0.0.1:8787` (click **Load Demo Target** to test immediately against the built-in NexusERP demo software).
