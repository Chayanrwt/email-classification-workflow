# Email Classification & Intelligent Response Workflow

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat&logo=python&logoColor=white)
![Azure](https://img.shields.io/badge/Azure-Logic_Apps_%26_App_Services-0078D4?style=flat&logo=microsoftazure&logoColor=white)
![LLM](https://img.shields.io/badge/Azure_OpenAI-GPT--4o--mini-10A37F?style=flat&logo=openai&logoColor=white)
![Architecture](https://img.shields.io/badge/Pattern-Event--Driven_%2B_HITL_Review_Queue-6366F1?style=flat)

An event-driven inbound email intake, classification, and CRM routing pipeline built with **Azure Logic Apps**, **Python (Azure App Services / Functions)**, and **Azure OpenAI**. It ingests incoming customer emails, extracts structured operational fields, enforces business-rule validation and confidence-based routing, and routes low-confidence or unmatched records to a **Human-in-the-Loop (HITL) review queue** before external responses are dispatched.

## Key Capabilities

* **Event-Driven Intake & Archival (`workflows/`):** Azure Logic Apps monitor shared mailboxes in real time, archive raw `.eml` payloads in Blob Storage for auditability, and filter out `.wav` voicemails, auto-reply loops, and exclusion-list senders before invoking LLMs.
* **Structured Field Extraction & Household Disambiguation (`backend/`):** Strips messy HTML boilerplate (`/v2/html2text`), queries CRM contacts, and uses a low-temperature **`gpt-4o-mini` Name Extraction Agent** to isolate the active sender from the latest email signature/body (ignoring quoted reply chains) when multiple contacts share one email address.
* **Multi-Stage AI Enrichment:**
  * **Intent & Priority Classification:** Categorizes inbound requests (`Sales` vs. `Service`), assigns urgency priority, and outputs a calibrated `confidence_score`.
  * **Thread Summarization & Status Detection:** Condenses long customer messages into structured CRM activity notes and determines whether follow-up action is still required.
* **Confidence Routing & Human-in-the-Loop (HITL) Safety:** High-confidence, validated records automatically create CRM Activities/Service Requests and move to `Completed`, while unknown senders, low-confidence classifications, or transient API errors route cleanly to an `Exceptions` review queue with the raw `.eml` attached so zero emails are dropped.

## System Architecture & Workflow

```mermaid
flowchart TD
    A[Inbound Email: Shared Mailbox Trigger] --> B[Archive Raw .eml to Blob Storage + Log Metadata to SQL]
    B --> C{Early Gate Checks:<br/>Voicemail / Loop / Exclusion List?}
    C -- Excluded or .wav --> D[Route to Voicemail Pipeline or Junk & Terminate]
    C -- Valid Text Email --> E[CRM Contact Lookup via API]
    E --> F{CRM Contact Matches?}
    F -- 0 Matches: Unknown Sender --> G[HITL Review Queue: Exceptions Folder + Alert Ops]
    F -- 2+ Matches: Shared Email --> H[LLM Name Disambiguation Agent: Signature & Body Extraction]
    F -- 1 Exact Match --> I[HTML-to-Text Preprocessing & Text Normalization]
    H --> I
    I --> J[LLM Enrichment: Category, Priority, Confidence Score & Summary]
    J --> K{Confidence >= Threshold &<br/>Business Rules Valid?}
    K -- No --> G
    K -- Yes --> L[Create CRM Activity / Service Request + Attach .eml]
    L --> M[Mark Email Read & Move to Completed]
```

## Repository Structure

```text
email-classification-workflow/
├── backend/                    # Python preprocessing, LLM classification, summarization & DB APIs
│   ├── main.py                 # FastAPI service entrypoint
│   ├── helpers/                # Email/thank-you classification, DSPy, speech & DB helpers
│   └── requirements.txt        # Pinned Python dependencies
├── workflows/                  # Event-driven Azure Logic Apps workflow definitions
│   ├── pcc_textmail_workflow.json
│   ├── pcc_voicemail_workflow.json
│   ├── grc_textmail_workflow.json
│   ├── email_classifier_agent.json
│   └── connections.json
├── docs/
│   └── architecture.md         # Routing thresholds, HITL rules & Phase 2 reply-drafting design
├── .env.example                # Environment variable template
├── .gitignore                  # Excludes secrets, local artifacts & binary files
└── README.md                   # Project overview & architecture
```

## Quickstart (Local Backend)

```bash
git clone [https://github.com/Chayanrwt/email-classification-workflow.git](https://github.com/Chayanrwt/email-classification-workflow.git)
cd email-classification-workflow
python -m venv .venv
source .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
cd backend
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```