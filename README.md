# Terravyn

Terravyn helps teams evaluate and compare market-entry opportunities for a product across target regions using evidence-backed research, weighted scoring, citation-grounded reporting, live SSE trace streaming, and human-in-the-loop approval.

---

## Problem

Evaluating new regional markets for a product usually breaks down in three ways:

1. **Unverified claims & hallucinations**: Generic LLM summaries mix real market signals with invented statistics or stale assumptions.
2. **Inconsistent regional comparisons**: Evaluating regions ad hoc makes it hard to compare demand, competition, regulatory friction, and distribution side by side.
3. **Opaque execution & missing human oversight**: Long-running research pipelines rarely expose what queries were run, where evidence gaps remain, or a clean approval gate before acting on recommendations.

Terravyn solves this with an evidence-first research agent that tracks unresolved gaps, enforces retry and stop rules, computes a deterministic weighted score backed by finding citations, strips ungrounded claims, streams every `plan`, `action`, `observation`, and `decision` event live over SSE, persists analyses and traces to MongoDB, and pauses at `awaiting_approval` until a user approves.

---

## Agent Loop

```mermaid
flowchart TD
    A["POST /api/analyses (pending -> running)"] --> B["Planner (ResearchPlan across 4 topics/region)"]
    B --> C["Per-Region Research Loop"]
    C --> D{"Tool call or Observation?"}
    D -- "Tool call (action)" --> E["ToolRouter dispatch + observation trace"]
    E --> F{"Empty result or failure?"}
    F -- "Empty result" --> G["Retry with new query/source (max 2)"]
    G --> D
    F -- "2 consecutive failures" --> H["Stop rule: repeated tool failure"]
    D -- "Weak / invalid observation" --> G
    D -- "Valid finding" --> I["Record Finding + resolve question gap"]
    I --> J{"Enough evidence or step limit (15)?"}
    J -- "No" --> C
    J -- "Yes" --> K["score_region (0.35 demand + 0.25 competitors + 0.20 regulations + 0.20 distribution)"]
    H --> K
    K --> L["compare_regions (side-by-side matrix + topic leaders)"]
    L --> M["write_plan + apply_source_rule (remove ungrounded claims)"]
    M --> N["awaiting_approval -> POST /api/analyses/{id}/approve -> approved"]
```

### Key Safeguards & Features
- **Planning (`server/prompts.py`, `server/agent.py`)**: Generates 1–2 targeted questions per topic (`demand`, `competitors`, `regulations`, `distribution`) per requested region and validates all regions/topics before launching tool calls.
- **Gap Tracking, Retries & Stop Rules (`server/agent.py`)**: Tracks unresolved `open_gaps`, retries empty tool results or weak (`low`-confidence) observations up to `MAX_RETRIES_PER_QUESTION = 2` with a different query/source, and stops cleanly on `enough evidence`, `MAX_TOOL_CALLS_PER_REGION = 15`, or `REPEATED_TOOL_FAILURE_LIMIT = 2`.
- **Weighted Region Scoring (`server/scoring.py`)**: Groq evaluates each topic (`0–100`) citing recorded `Finding` IDs; Python computes the weighted total deterministically:
  `overall_score = 0.35 * demand + 0.25 * competitors + 0.20 * regulations + 0.20 * distribution`
- **Multi-Region Comparison (`server/comparison.py`)**: Ranks regions side by side, calculates `score_spread`, `leader_margin`, per-topic leaders, and renders a Markdown comparison table.
- **Grounded Report & Source Rule (`server/report.py`, `server/grounding.py`)**: Produces an executive summary and ranked regional entry plans where every claim links to a `finding_id` with a bounded `confidence` label (`low`, `medium`, `high`). `apply_source_rule` removes any claim lacking a supporting finding.
- **Live SSE Streaming & MongoDB Persistence (`server/routes.py`, `server/db.py`)**: Persists `analyses` and `traces` collections in MongoDB and streams `snapshot`, `plan`, `action`, `observation`, `decision`, and `done` events via `GET /api/analyses/{id}/stream` (supporting `Last-Event-ID` / `after_seq` replay).
- **Human Approval & What-If Pricing (`server/routes.py`, `client/src/components/`)**: Holds completed runs at `awaiting_approval` until `POST /api/analyses/{id}/approve`, and supports non-mutating alternate price-band re-scoring via `POST /api/analyses/{id}/what-if`.

---

## Tools

All research tools are registered on `ToolRouter` (`server/tool_router.py`) with strict Pydantic input validation:

| Tool | Purpose | Key Behavior & Safeguards |
| --- | --- | --- |
| `query_demographics` | Look up demographic indicators (`server/data_tools.py`) | Reads `server/data/demographics.csv` for supported regions (`North America`, `Western Europe`, `South Asia`, `Southeast Asia`); flagged `synthetic_mock`. |
| `get_competitors` | Retrieve regional competitor examples (`server/data_tools.py`) | Reads `server/data/competitors.json`; marked as fictional `synthetic_mock` development placeholders. |
| `check_regulations` | Retrieve generic regulation check placeholders (`server/data_tools.py`) | Reads `server/data/regulations.json` with optional `topic` filter (`consumer_privacy`, `product_safety_and_labeling`). |
| `web_search` | Search live web sources via Tavily (`server/web_tools.py`) | Returns `title`, `snippet`, and `url`. Includes a thread-safe TTL/LRU `SearchCache` (1h TTL, 256 entries, normalized query keys; disable with `SEARCH_CACHE_ENABLED=false`). |
| `fetch_page` | Fetch and extract public web page text (`server/fetch_tools.py`) | Enforces `http`/`https` schemes, SSRF private/loopback IP blocking (including redirect revalidation), text content checks, and a 1 MB response size limit. |

---

## Setup

### Prerequisites
- Python 3.12+ (project `.venv` tested with Python 3.14)
- Node.js 20+ & npm
- MongoDB instance (local or Atlas)
- API keys for [Groq](https://console.groq.com/) and [Tavily](https://tavily.com/)

### 1. Environment Variables
Copy `.env.example` to `.env` in the repository root and fill in your credentials:

```env
MONGODB_URI=mongodb://localhost:27017
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=llama-3.3-70b-versatile
SEARCH_API_KEY=your_tavily_api_key
```

Optional: set `SEARCH_CACHE_ENABLED=false` to bypass the in-memory `web_search` cache.

### 2. Backend Setup & Run
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r server\requirements.txt
uvicorn server.main:app --reload --port 8000
```

API endpoints:
- `GET /health`
- `POST /api/analyses`
- `GET /api/analyses`
- `GET /api/analyses/{analysis_id}`
- `GET /api/analyses/{analysis_id}/traces`
- `GET /api/analyses/{analysis_id}/stream`
- `POST /api/analyses/{analysis_id}/approve`
- `POST /api/analyses/{analysis_id}/what-if`

### 3. Frontend Setup & Run
```powershell
cd client
npm install
npm run dev
```

Vite serves the React UI on `http://localhost:5173` and proxies `/api` and `/health` requests to `http://127.0.0.1:8000`. To build production assets:

```powershell
cd client
npm run build
```

### 4. Tests & Evaluation
```powershell
.venv\Scripts\python.exe -m unittest discover -s server\tests -v
.venv\Scripts\python.exe -m unittest discover -s eval -v
.venv\Scripts\python.exe -m eval.evaluate
```

---

## Screenshots

### Workspace: Input Form, Approval Gate & Side-by-Side Score Comparison
![Terravyn Workspace with Input Form, Approval Panel, and Side-by-Side Score Table](docs/screenshots/workspace.png)

### What-If Pricing Simulator & Evidence-Backed Report View
![Terravyn What-If Pricing Simulator and Report View with Sources and Confidence Labels](docs/screenshots/report-and-trace.png)

---

## Evaluation Results

Evaluation scenarios live in [`eval/scenarios.json`](eval/scenarios.json) and are executed deterministically via [`eval/evaluate.py`](eval/evaluate.py) (mocked LLM/tool fixtures) to measure task success, groundedness, steps per region, and recovery.

### Aggregate Metrics (`python -m eval.evaluate`)
- **Task Success**: `100.0%` (`7/7` scenarios passed)
- **Groundedness**: `100.0%` (`39/39` claims linked to supporting findings; `39/39` confidence-bounded)
- **Steps / Region**: `0.42` tool calls per region (`max 2`), `11.58` trace steps per region across `12` region runs
- **Recovery**: `100.0%` (`4/4` recovery events succeeded across empty tool result retries, partial tool failures, low-confidence bounding, and ungrounded claim removal)

### Per-Scenario Breakdown

| Scenario | Pass | Grounded Claims | Tool Calls / Region | Trace Steps / Region | Recovery |
| --- | --- | --- | ---: | ---: | --- |
| `scn-01-single-region-strong` | PASS | 6/6 | 1.00 | 13.00 | - |
| `scn-02-multi-region-winner` | PASS | 6/6 | 0.00 | 11.00 | - |
| `scn-03-empty-tool-retry` | PASS | 5/5 | 2.00 | 17.00 | 1/1 |
| `scn-04-partial-tool-failure` | PASS | 6/6 | 1.00 | 9.50 | 1/1 |
| `scn-05-low-confidence-caution` | PASS | 5/5 | 0.00 | 12.00 | 1/1 |
| `scn-06-grounding-removes-unlinked-claim` | PASS | 3/3 | 0.00 | 11.00 | 1/1 |
| `scn-07-three-region-tradeoffs` | PASS | 8/8 | 0.00 | 11.00 | - |

### Test Suite Coverage
- **Backend unit & integration tests (`server/tests`)**: `81` passing tests (with mocked Groq/HTTP clients and an in-memory fake MongoDB database).
- **Evaluation unit tests (`eval`)**: `4` passing tests.
- **Frontend production build (`client`)**: `npm run build` (`vite build`) passes (`97` modules transformed).
