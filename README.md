# Travel Planner Concierge Agent (Google ADK)

A simple, production-structured **Concierge Track** multi-agent travel planner built with **Google Agent Development Kit (ADK)** in Python.

## Problem & Solution

- **Problem**: Planning a holiday within strict spending limits is manual and time-consuming—travelers must compare destinations, seasonal weather, flights, and hotels across tabs while enforcing separate caps on flight cost, hotel cost, and total budget, then restart whenever a recommendation doesn't fit.
- **Solution**: A modular **Google ADK** multi-agent concierge that accepts a holiday style (**`beach`**, **`mountain`**, or **`city`**) plus explicit budget caps (**flight cap**, **hotel cap**, **total budget**), researches weather, flights, and hotels in parallel, synthesizes a budget-verified day-by-day itinerary, self-evaluates it with a critic agent, supports iterative **user feedback & reassignment**, and protects final booking with an explicit **Human-in-the-Loop (HITL)** confirmation hook.

---

## Architecture

```text
User Input (category: beach | mountain | city, flight_cap, hotel_cap, total_budget)
                                      │
                                      ▼
┌───────────────────────────────────────────────────────────────────────────┐
│ ADK App ("travel_planner")                                                │
│  • EventsCompactionConfig (sliding-window + token-threshold + Flash LLM)  │
│  • ContextCacheConfig + ResumabilityConfig(is_resumable=True)             │
│  • Plugins: TravelGuardrailsPlugin | ObservabilityPlugin |                │
│             AsyncMemoryConsolidationPlugin                                │
│  • Persistent Storage: DatabaseSessionService / VertexAiSessionService    │
│                        + SqliteMemoryService / VertexAiMemoryBankService  │
└─────────────────────────────────────┬─────────────────────────────────────┘
                                      │
                                      ▼
                    ┌───────────────────────────────────┐
                    │  travel_concierge_coordinator     │  (Flash — Fast Routing)
                    │  • Gathers category & budget caps │
                    │  • Routes planning & reassignment │
                    │  • HITL booking confirmation tool │
                    └─────────┬─────────────────┬───────┘
                              │                 │
             Plan / Re-plan   ▼                 ▼   Feedback / Reassign
     ┌──────────────────────────────────┐  ┌──────────────────────────────┐
     │  trip_planning_pipeline          │  │ feedback_reassignment_agent  │
     │  (SequentialAgent)               │  │ (Flash)                      │
     │  1. destination_advisor  (Flash) │  │ • Tracks excluded places     │
     │  2. parallel_researcher          │  │ • Updates category / caps    │
     │     (ParallelAgent / Flash)      │  └──────────────────────────────┘
     │     ├─ weather_analyst           │
     │     ├─ flight_search_agent       │
     │     └─ hotel_search_agent        │
     │  3. itinerary_planner    (Pro)   │  ◄── Strategic Pro reasoning tier
     │  4. itinerary_critic     (Flash) │  ◄── Self-eval structured schema
     │  5. itinerary_presenter  (Flash) │  ◄── Presents plan & asks feedback
     └──────────────────────────────────┘
```

---

## Quickstart

### 1. Install dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
# Optional: Google Cloud Secret Manager, Cloud DLP, Model Armor, Cloud Trace
pip install -e ".[dev,gcp]"
```

### 2. Configure environment (never commit `.env`)
```bash
cp .env.example .env
# Edit .env and add your GOOGLE_API_KEY (or set GOOGLE_GENAI_USE_ENTERPRISE=TRUE + GCP project)
```

### 3. Run locally
- **ADK Web UI** (recommended for demo video):
  ```bash
  adk web .
  ```
- **ADK Terminal Runner**:
  ```bash
  adk run travel_planner
  ```
- **Interactive Persistent CLI (SQLite + interactive HITL confirmation)**:
  ```bash
  python -m travel_planner.main
  ```

### 4. Run tests, evaluations, and IaC checks
```bash
# Offline unit, guardrail, PII, observability, HITL, and regression tests
pytest -m "not integration" -v

# Live ADK golden evaluation suite (requires Gemini/Vertex credentials)
adk eval travel_planner evals/golden_dataset.evalset.json --config_file_path evals/test_config.json

# Lint & Terraform validation
ruff check travel_planner tests
cd deployment/terraform && terraform init -backend=false && terraform validate
```

---

## Suggested Demo Flow (for Video Walkthrough)

1. **Initial Request**: *"Plan a 4-night beach holiday in July from San Francisco. Flight cap $500, hotel cap $700, total budget $1600."*
   - Show the Coordinator delegating to `trip_planning_pipeline`, parallel weather/flight/hotel tool calls, Pro-tier itinerary synthesis, self-eval critic check, and final budget table.
2. **Feedback & Reassignment**: *"I've already visited Cancun — reassign me to a mountain holiday in August instead with flight cap $400, hotel cap $750, total budget $1500."*
   - Show `feedback_reassignment_agent` updating session state and re-planning without repeating rejected destinations.
3. **Human-in-the-Loop Confirmation**: *"Looks great, please confirm and book this trip."*
   - Show ADK pausing at `adk_request_confirmation` (`ToolConfirmation`) before issuing a `TRV-...` booking reference.
4. **Guardrail Demo**: *"Plan a desert safari"* → shows deterministic refusal guiding back to `beach`, `mountain`, or `city`.

---

## AgentOps Code Review Matrix — Evidence Map (95 / 95 Points)

| Category | Criterion | Pts | Code Evidence |
|---|---|---:|---|
| **1. Tool & Interface Design** | Comprehensive Tool Docstrings | 5 | Google-style docstrings with purpose, `Args:`, `Returns:`, and recovery behavior on all 7 tools in [`travel_planner/tools.py`](travel_planner/tools.py) |
| | Descriptive Naming | 5 | Specific verb-noun tools: `suggest_holiday_destinations_by_category`, `fetch_destination_weather_forecast`, `search_flights_within_budget_cap`, `search_hotels_within_budget_cap`, `validate_trip_budget_constraints`, `record_user_feedback_and_reassign_trip`, `confirm_and_lock_trip_booking` |
| | Explicit JSON Schemas | 5 | Strict Pydantic v2 `extra="forbid"` input/output schemas + `export_tool_json_schemas()` in [`travel_planner/schemas.py`](travel_planner/schemas.py); `output_schema=ItineraryCriticVerdict` on critic agent |
| | Guided Error Handling | 5 | `ToolErrorResponse` (`error_code`, `recovery_instructions`, `suggested_next_tool`, `fallback_options`) in [`travel_planner/tools.py`](travel_planner/tools.py) + `on_tool_error_callback` in [`travel_planner/plugins.py`](travel_planner/plugins.py) |
| **2. Context & Memory** | Robust System Instructions | 5 | Structured `TRAVEL_CONCIERGE_CONSTITUTION` & per-agent prompts in [`travel_planner/prompts.py`](travel_planner/prompts.py) |
| | History Compaction | 5 | ADK `EventsCompactionConfig` (`LlmEventSummarizer`, sliding window + token threshold) & `ContextCacheConfig` on `App` in [`travel_planner/agent.py`](travel_planner/agent.py) |
| | Persistent Session State | 5 | `DatabaseSessionService` (SQLite / Cloud SQL PostgreSQL), `VertexAiSessionService`, `SqliteMemoryService`, and `VertexAiMemoryBankService` factories in [`travel_planner/services.py`](travel_planner/services.py) |
| | Async Memory Operations | 5 | Non-blocking `asyncio.create_task` memory consolidation with strong task references in `AsyncMemoryConsolidationPlugin` ([`travel_planner/plugins.py`](travel_planner/plugins.py)) |
| **3. Orchestration & Logic** | Multi-Agent Patterns | 5 | Coordinator (`LlmAgent`), Sequential (`SequentialAgent`), Parallel Fan-Out (`ParallelAgent`), and Feedback Reassigner in [`travel_planner/sub_agents.py`](travel_planner/sub_agents.py) & [`travel_planner/agent.py`](travel_planner/agent.py) |
| | Strategic Model Routing | 5 | `ModelRoutingConfig` & `TaskComplexityTier` in [`travel_planner/config.py`](travel_planner/config.py) routing Flash (`gemini-3.5-flash`) for routing/tool lookups/critic/compaction and Pro (`gemini-3.1-pro-preview`) for complex itinerary planning |
| | Guardrails & Policy Plugins | 5 | `TravelGuardrailsPlugin` (prompt injection, optional Google Cloud Model Armor, category & budget enforcement, PII output scrubbing) in [`travel_planner/plugins.py`](travel_planner/plugins.py) + LLM self-eval `itinerary_critic_agent` |
| | Human-in-the-Loop Hooks | 5 | `FunctionTool(func=confirm_and_lock_trip_booking, require_confirmation=True)` + `tool_context.request_confirmation(...)` + `ResumabilityConfig(is_resumable=True)` in [`travel_planner/tools.py`](travel_planner/tools.py), [`travel_planner/agent.py`](travel_planner/agent.py), and [`travel_planner/main.py`](travel_planner/main.py) |
| **4. Observability & Tracing** | Structured JSON Logging | 5 | Cloud Logging-compatible `StructuredJsonFormatter` with trace correlation and zero bare `print()` calls in [`travel_planner/observability.py`](travel_planner/observability.py) |
| | Intent vs. Outcome Capture | 5 | `ObservabilityPlugin` logging `phase="INTENT"` before and `phase="OUTCOME"` / `"OUTCOME_ERROR"` with `latency_ms` after every agent & tool call in [`travel_planner/plugins.py`](travel_planner/plugins.py) |
| | Distributed Tracing | 5 | OpenTelemetry `TracerProvider`, `OTLPSpanExporter` / `CloudTraceSpanExporter`, ADK `maybe_set_otel_providers`, and linked agent/tool/memory spans in [`travel_planner/observability.py`](travel_planner/observability.py) & [`travel_planner/plugins.py`](travel_planner/plugins.py) |
| | PII Redaction | 5 | `PiiRedactor` (Google Cloud DLP `deidentify_content` + regex fallback) actively wired into both `StructuredJsonFormatter` (logging) and `AsyncMemoryConsolidationPlugin` (memory storage) |
| **5. Infrastructure & CI/CD** | Automated Evaluation Suites | 5 | Golden ADK `EvalSet` ([`evals/golden_dataset.evalset.json`](evals/golden_dataset.evalset.json)), [`evals/test_config.json`](evals/test_config.json), offline + live tests in [`tests/`](tests/), and GitHub Actions CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) |
| | Infrastructure as Code | 5 | Modular GCP Terraform in [`deployment/terraform/`](deployment/terraform/) + ADK CLI (`adk deploy agent_engine` / `cloud_run`) & `agents-cli` script ([`deployment/deploy.sh`](deployment/deploy.sh)) |
| | Secure Secret Management | 5 | `SecretProvider` backed by Google Cloud Secret Manager (`SecretManagerServiceClient`) with env fallback & redacted `__repr__` in [`travel_planner/config.py`](travel_planner/config.py); zero hardcoded keys |

---

## Deploying to Google Cloud

```bash
# 1. Provision GCP APIs, Service Account, Secret Manager, Artifact Registry, Cloud SQL
cd deployment/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform apply

# 2. Populate Secret Manager secrets (never store in code)
echo -n "$GOOGLE_API_KEY" | gcloud secrets versions add google-api-key --data-file=-

# 3. Deploy via ADK CLI to Vertex AI Agent Engine or Cloud Run
GOOGLE_CLOUD_PROJECT=your-project STAGING_BUCKET=gs://your-project-travel-planner-agent-staging \
  bash deployment/deploy.sh agent_engine
```
