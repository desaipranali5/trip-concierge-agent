# Trip Concierge Agent

A synthetic, production-structured multi-agent travel planning and booking concierge built with the **Google Agent Development Kit (ADK)**, demonstrating AgentOps best practices across tool design, context/memory management, multi-agent orchestration, observability, and infrastructure-as-code.

> **Disclaimer:** All flights, hotels, loyalty policies, and booking confirmations in this repository are **100% synthetic mock data** for educational and evaluation purposes. No real bookings, payments, or external customer data are used.

## Architecture

```mermaid
flowchart TD
    U[User Query] --> G[Before-Model Guardrails & PII Redactor]
    G --> C[Coordinator Agent<br/>trip_concierge_coordinator]
    C -->|Intent: plan| P[Sequential Pipeline<br/>trip_planning_pipeline]
    P --> R[Research Agent<br/>gemini-2.5-flash]
    R --> A[Budget & Policy Auditor<br/>gemini-2.5-pro]
    A --> L[Quality Loop max=2<br/>itinerary_quality_loop]
    L --> D[Itinerary Drafter]
    D --> Q[Self-Eval Critic<br/>gemini-2.5-pro]
    C -->|Intent: book| B[Booking Execution Agent<br/>HITL Gate Required]
    B --> H[LongRunningFunctionTool<br/>request_booking_confirmation]
    H -->|Human APPROVED Token| X[execute_confirmed_booking]
    R & A & B --> O[OpenTelemetry Tracing +<br/>Structured JSON Intent/Outcome Logs]
    C --> M[Persistent Session Store<br/>SQLite / Vertex AI Session Service]
    M --> W[Async Memory Consolidator<br/>Background asyncio.Queue Worker]
    S[Google Cloud Secret Manager] --> C
```

## AgentOps Rubric Alignment

| Area | Implementation |
| --- | --- |
| **Tool & Interface Design** | Google-style docstrings, specific tool names, strict Pydantic v2 JSON schemas (`extra="forbid"`), guided error recovery payloads (`recovery_instructions`). |
| **Context & Memory** | Constitutional prompts (`prompts.py`), ADK `EventsCompactionConfig` + token-budgeted sliding window (`context_memory.py`), SQLite + Vertex AI persistent sessions (`session_store.py`), async background memory consolidation (`memory_worker.py`). |
| **Orchestration & Logic** | Coordinator + `SequentialAgent` + `LoopAgent` (`agent.py`), Flash/Pro model routing (`model_router.py`), ADK guardrail plugin + self-eval (`guardrails.py`), HITL `LongRunningFunctionTool` + approval gate (`hitl.py`). |
| **Observability & Tracing** | Structured JSON logs (`observability.py`), correlated intent-vs-outcome logging (`before_tool_callback` / `after_tool_callback`), OpenTelemetry distributed tracing (`tracing.py`), active PII redaction + optional Cloud DLP adapter (`pii_redactor.py`). |
| **Infrastructure & CI/CD** | Golden dataset evaluation harness (`eval/golden_dataset.json`, `eval/run_eval.py`), unit test suite (`tests/`), GitHub Actions CI (`.github/workflows/ci.yml`), Terraform IaC (`terraform/`), Secret Manager provider (`secrets.py`). |

## Repository Layout

```text
.
├── .github/workflows/ci.yml      # Lint, unit tests, golden eval, Terraform checks, secret check
├── Dockerfile                    # Non-root container image
├── pyproject.toml                # Package metadata and dependencies
├── .env.example                  # Environment variable template (no real secrets)
├── src/trip_concierge/
│   ├── agent.py                  # ADK Coordinator, SequentialAgent, LoopAgent, App wiring
│   ├── config.py                 # Typed runtime configuration
│   ├── context_memory.py         # ADK compaction/cache config + sliding-window compactor
│   ├── guardrails.py             # ADK plugin: prompt-injection, policy, self-eval, Model Armor hook
│   ├── hitl.py                   # Human-in-the-loop approval store & LongRunningFunctionTool
│   ├── memory_worker.py          # Async background memory extraction & consolidation
│   ├── model_router.py           # Strategic Flash vs. Pro routing
│   ├── observability.py          # Structured JSON logging + intent vs. outcome tracking
│   ├── pii_redactor.py           # Deterministic PII scrubber + optional Cloud DLP adapter
│   ├── prompts.py                # Constitutional system instructions per agent
│   ├── schemas.py                # Strict Pydantic v2 input/output JSON schemas
│   ├── secrets.py                # Google Cloud Secret Manager client with TTL cache
│   ├── session_store.py          # SQLite durable sessions + Vertex AI session service factory
│   ├── tools.py                  # Descriptive tools with docstrings & guided error recovery
│   └── tracing.py                # OpenTelemetry distributed tracing setup
├── eval/
│   ├── golden_dataset.json       # Golden regression test dataset
│   └── run_eval.py               # Automated evaluation runner with score thresholds
├── tests/
│   └── test_agent_unit.py        # Comprehensive unit test suite
└── terraform/
    ├── versions.tf               # Terraform & Google provider constraints
    ├── variables.tf              # Configurable deployment parameters
    ├── main.tf                   # Least-privilege SA, APIs, Secret Manager shell, AR, Cloud Run, monitoring
    └── outputs.tf                # Provisioned resource outputs
```

## Quick Start

### 1. Local Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

### 2. Run Unit Tests & Golden Evaluation

```bash
python3 -m unittest discover -s tests -v
python3 eval/run_eval.py
```

### 3. Run Locally with ADK

```bash
adk web src
```

### 4. Deploy with Terraform / Agents CLI

```bash
cd terraform
terraform init
terraform plan -var="project_id=YOUR_GCP_PROJECT_ID"
terraform apply -var="project_id=YOUR_GCP_PROJECT_ID"
```

Or deploy to Vertex AI Agent Engine using Google Cloud `agents-cli` / ADK CLI:

```bash
adk deploy agent_engine \
  --project=YOUR_GCP_PROJECT_ID \
  --region=us-central1 \
  src/trip_concierge
```

## Security & Secret Hygiene

- Never commit `.env`, API keys, service account JSON files, or Terraform state files.
- Secrets are fetched at runtime from **Google Cloud Secret Manager** via `SecretManagerProvider`.
- All logs and persisted memories pass through `redact_pii()` before storage or emission.
- Booking execution is blocked until a human reviewer approves the explicit HITL ticket.
