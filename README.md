# SEO Blog Posting Automation

> An end-to-end pipeline for agency SEO blogging. It reads SE Ranking keyword data, proposes topics with AI, writes full articles into Google Docs in three Groq stages, and publishes them to **Blogger, Dev.to, Tumblr and Substack**. Everything is managed from Google Sheets, and a person approves the work at two checkpoints.

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-LLM-F55036)
![Google APIs](https://img.shields.io/badge/Google-Sheets%20%7C%20Docs%20%7C%20Drive%20%7C%20Blogger-4285F4?logo=google&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-1.55-2EAD33?logo=playwright&logoColor=white)
![pytest](https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white)

---

## Table of contents

- [Why this project](#why-this-project)
- [Pipeline](#pipeline)
- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Usage](#usage)
- [Client sheet layout](#client-sheet-layout)
- [Testing](#testing)
- [Design decisions](#design-decisions)
- [Further documentation](#further-documentation)

---

## Why this project

An agency that blogs for many clients repeats the same loop every month. It checks which keywords are rising or falling, decides what to write, drafts the articles, gets them reviewed, and posts them on several platforms. Done by hand, that means hours of copy-pasting between SE Ranking, Google Docs and four publishing dashboards.

This project automates that loop, and people keep the two decisions that matter:

1. **Which topics** should be written.
2. **Which finished articles** are good enough to publish.

---

## Pipeline

```mermaid
flowchart TD
    M[(Master sheet<br/>Clients)] -->|1. Sync clients| S[Client workflow sheets<br/>monthly tabs + dropdowns]
    SR[SE Ranking API] --> P
    P[2. Scheduled AI agent<br/>keyword segmentation → topic proposals] --> S
    S --> A1{Human: ApproveKeyword = yes}
    A1 -->|3. Generate| G[Groq: brief → part 1 → editor pass<br/>validated at every stage]
    G --> D[Google Doc<br/>link written to sheet]
    D --> A2{Human: ApprovedBlog = yes<br/>+ choose publishSite}
    A2 -->|4. Publish / draft| B[Blogger]
    A2 --> V[Dev.to]
    A2 --> T[Tumblr]
    A2 --> SS[Substack]
    B & V & T & SS -->|URL + status| S
```

| Step | What happens |
| :--- | :--- |
| **1. Sync clients** | Reads active clients from the master sheet and matches each one to its SE Ranking project. Creates or updates the client's workflow spreadsheet and the current month's tab, with `yes`/`no` and `publishSite` dropdowns. |
| **2. Topic proposals** | A scheduled AI agent ([`docs/TOPIC_SCHEDULER.md`](docs/TOPIC_SCHEDULER.md)) sorts each client's keywords into groups: *top-10 small gain*, *outside-top-10 big gain*, *big drop* and *potential but flat*. It picks up to 4 keywords and writes 3 different topic angles for each, skipping topics already used in earlier months. |
| **3. Generate blogs** | For approved topics, Groq writes the article in three validated stages. The result is saved as a Google Doc in the client's Drive folder. |
| **4. Publish** | Approved Docs are converted to clean HTML or Markdown and posted as **drafts or live posts** to the platform chosen in the sheet. The post URL and status are written back. |

---

## Features

### Three-stage article generation
1. **Brief:** a plain-text outline built from the topic, keywords, target country, service and the client's verified brand context.
2. **Part 1:** the first section of the article, written from the brief.
3. **Editor pass:** completes the article with the remaining sections, **exactly five unique FAQs**, a conclusion and a call to action. It returns only a minimal JSON object (`blog_markdown`), and the metadata (title, meta description, slug, word count) is built locally.

Each stage is checked in `services/blog_validation.py`: one H1, the required sections, the keywords, relevance to the target country and the FAQ structure. The brief and Part 1 are **saved**, so an interrupted run carries on instead of starting the row again.

### Guardrails against made-up content
- Brand context comes only from the `ClientDetails` column. If it's blank, the model is told **not to invent** claims, awards, clients or credentials.
- Cleanup (`blog_cleanup.py`) only makes conservative repairs. It never makes up facts or rebuilds cut-off JSON.
- Word count is a soft target. A useful article isn't rejected just for being a little long or short.

### Multi-platform publishing
| Platform | Integration |
| :--- | :--- |
| Blogger | Google Blogger API v3 with OAuth. Supports **several Blogger accounts**, chosen in the app. |
| Dev.to | Dev.to REST API (articles and drafts) |
| Tumblr | Tumblr API with OAuth 1.0a |
| Substack | **Playwright** attached by CDP to a dedicated Chrome session where you logged in yourself, so passwords are never automated |

### Safe, recoverable operations
- **You see what will happen first:** the exact number of posts per client and platform (Blogger, Dev.to, Tumblr, Substack) is shown before anything runs.
- **Draft mode**, or live publishing that needs an explicit **`Y`** confirmation.
- **One row at a time:** each result is written to the sheet before the next row starts, and a failure stops work for that client.
- **Retries** for temporary Google API errors (`google_retry.py`), and a **daily cap on generated blogs** that is saved between runs.
- Short random delays between Substack requests and posts.

---

## Architecture

The code is organised as single-purpose **services** with dependencies passed in, so each one can be tested on its own.

```
.
├── main.py                         # CLI menu (dependency-injected for testing)
├── config/settings.py              # Typed, validated settings loaded from .env
├── models/client.py                # Client / project data models
├── prompts/blog_generation/        # Brief, part-1 and editor prompts + templates
├── services/
│   ├── se_ranking_service.py       # SE Ranking projects, engines, keyword metrics
│   ├── master_sheet_service.py     # Master "Clients" sheet
│   ├── client_sync_service.py      # Step 1 orchestration
│   ├── client_spreadsheet_service.py, sheet_layout_service.py, blog_workflow_sheet_service.py
│   ├── groq_client.py              # Groq API client with retryable-error handling
│   ├── groq_daily_usage.py         # Daily blog limit, saved between runs
│   ├── blog_generation_service.py  # Step 3: three-stage generation
│   ├── blog_validation.py, blog_cleanup.py, blog_markdown_parser.py
│   ├── google_auth_service.py      # OAuth installed-app flow
│   ├── google_doc_service.py, google_doc_html_service.py, google_drive_service.py
│   ├── google_retry.py             # Retries for temporary Google API failures
│   ├── blog_publishing_service.py  # Step 4 orchestration (draft / publish)
│   ├── blogger_service.py, blogger_account_service.py
│   ├── devto_service.py, tumblr_service.py, substack_service.py
│   └── client_registry_service.py, client_selection.py, active_client.py
├── utils/                          # Logging setup, name helpers
├── tests/                          # pytest suite
├── docs/
│   ├── USER_GUIDE.md               # Step-by-step monthly workflow for operators
│   └── TOPIC_SCHEDULER.md          # Instructions for the topic-proposal agent
├── install.bat / run.bat           # One-click Windows setup and launch
├── requirements.txt
└── .env.example
```

---

## Tech stack

| Area | Tools |
| :--- | :--- |
| Language | Python |
| LLM | Groq (`gpt-oss-120b` primary, `gpt-oss-20b` secondary) |
| SEO data | SE Ranking API |
| Google | Sheets, Docs, Drive and Blogger APIs (`google-api-python-client`, OAuth) |
| Publishing | Dev.to REST, Tumblr (OAuth 1.0a via `requests-oauthlib`), Substack via Playwright |
| Config | `python-dotenv`, typed settings dataclass |
| Tests | pytest |

---

## Getting started

### Prerequisites
- Python 3.10+
- Google Chrome (used for Substack sign-in)
- A Google Cloud project with the **Sheets, Docs, Drive and Blogger APIs** turned on, and an **OAuth desktop client**
- An SE Ranking API key and a Groq API key
- API keys for Dev.to and Tumblr, only if you publish there

### Installation

**Windows (one click):**
```bat
install.bat
```
This creates the virtual environment, installs the packages, creates the runtime folders and checks for Chrome.

**Manual:**
```bash
git clone https://github.com/CoderShivamGusain/SEO-Blog-Posting-Automations.git
cd SEO-Blog-Posting-Automations
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### Credentials
1. `cp .env.example .env` and fill in your values.
2. Put your Google OAuth desktop client file at `credentials/credentials.json`. The first run opens a browser for consent and saves `credentials/token.json`.
3. For Substack, log in once yourself in the dedicated Chrome profile that the app opens.

> `.env`, `credentials/`, `substack_auth/` (browser session), `data/` (client registry and publish state) and `logs/` are all in `.gitignore`. Never commit them.

---

## Configuration

See [`.env.example`](.env.example) for the full list.

| Area | Variables |
| :--- | :--- |
| Google / Sheets | `GOOGLE_CREDENTIALS_FILE`, `GOOGLE_TOKEN_FILE`, `MASTER_SHEET_ID`, `MASTER_SHEET_TAB`, `BLOGGER_DOCS_ROOT_FOLDER_ID` |
| SE Ranking | `SE_RANKING_API_KEY` |
| Generation | `GROQ_API_KEY`, `GROQ_PRIMARY_MODEL`, `GROQ_SECONDARY_MODEL`, `GROQ_MAX_COMPLETION_TOKENS`, `GROQ_DAILY_BLOG_LIMIT`, `BLOG_MIN_WORDS`, `BLOG_MAX_WORDS` |
| Dev.to / Tumblr | `DEVTO_API_KEY`, `TUMBLR_CONSUMER_KEY`, `TUMBLR_CONSUMER_SECRET`, `TUMBLR_OAUTH_TOKEN`, `TUMBLR_OAUTH_TOKEN_SECRET` |
| Substack | `SUBSTACK_PUBLICATION_SUBDOMAIN`, `SUBSTACK_AUTH_MODE`, `SUBSTACK_CDP_URL`, publish/request delays, `SUBSTACK_SEND_EMAIL` |

Settings are checked per task. For example, syncing clients needs only the Google and SE Ranking settings, so you can run part of the pipeline without filling in every key.

---

## Usage

```bat
run.bat
```
or `python main.py`:

```
SEO Blog Posting Automation

1. Sync clients
2. Generate complete blogs with Groq
3. Publish approved blogs to selected sites
4. Refresh monthly sheet layout only
5. Exit
```

**A typical month:**
1. **Sync clients** (option 1) at the start of the month, or when clients change.
2. Topic proposals arrive automatically on the 10th, the 20th and the last day of the month.
3. Set `ApproveKeyword = yes` on the topics you want written, then run **option 2**.
4. Review each Google Doc, set `ApprovedBlog = yes` and choose `publishSite`.
5. Run **option 3**, check the preview, then choose **drafts** or **publish**.

---

## Client sheet layout

| Column | Set by | Purpose |
| :--- | :--- | :--- |
| `Service / Practice Area`, `Blog Topic`, `Explanation` | Agent | Proposed topic and why it was chosen |
| `Primary Keyword`, `Secondary Keywords`, `Service`, `Country` | Agent | Targeting for the article |
| `ApproveKeyword` | **Human** | `yes` → generate this blog |
| `GeneratedBlog` | App | Google Doc link |
| `ApprovedBlog` | **Human** | `yes` → ready to post |
| `publishSite` | **Human** | `blogger` · `dev.to` · `tumblr` · `substack` · `none` |
| `Posted`, `Published URL`, `Last Status`, `Last Updated` | App | Draft or live status and post URL |

---

## Testing

```bash
pytest -q
```

The tests run offline with fake services passed in. They cover the menu routing and the three-stage generation flow, including reusing a saved brief and Part 1, validation and the editor-pass output.

---

## Design decisions

- **Two human checkpoints.** AI handles volume, but people choose what to write and what to publish. That protects each client's reputation.
- **Stages instead of one huge prompt.** A brief, a first part and an editor pass give more consistent structure than a single long call, and each stage can be checked and resumed on its own.
- **Minimal JSON from the model.** Only the article body comes back as JSON, and the metadata is built locally. That makes parsing failures from long outputs much less likely.
- **The sheet is the source of truth.** Every action writes its result back before moving on, so the team always sees the real state.
- **Manual login for browser-based platforms.** Substack automation reuses a session you signed into yourself. No password is ever stored or typed by code.

---

## Further documentation

- [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md): the full monthly workflow for operators
- [`docs/TOPIC_SCHEDULER.md`](docs/TOPIC_SCHEDULER.md): rules and segmentation logic for the topic-proposal agent

---

**Author:** [Shivam Gusain](https://github.com/CoderShivamGusain)
