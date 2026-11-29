# Email Classification & Intelligent Response Workflow — Architecture Notes

## 1. Event-Driven Intake & Guardrails
- **Ingestion:** Stateful Azure Logic Apps poll inbound mailboxes, assign a correlation GUID, archive the raw `.eml` file to Blob Storage, and persist message/attachment records in SQL.
- **Pre-LLM Filtering:** Skips `.wav` voicemail attachments (routed to a separate Speech-to-Text pipeline), blocks internal notification loops, and checks an exclusion list before making LLM calls.

## 2. Shared-Email Sender Disambiguation
- When a CRM lookup returns multiple contacts for a shared household email address, a low-temperature (`0.1`) `gpt-4o-mini` agent extracts `FirstName`, `LastName`, and `NickName`.
- **Extraction Hierarchy:** Parses only the newest message (stripping quoted `"From:"` / `"Original Message"` chains) with priority `Signature > Body > Subject`, expanding unambiguous nicknames (`Bob -> Robert`) while preserving ambiguous nicknames (`Alex`, `Mo`, `Chris`) to avoid false account links.

## 3. Confidence Routing & HITL Review Queues
- Every classification outputs a structured JSON payload (`category`, `priority`, `confidence_score`, `summary`, `status`).
- A global `Try / Catch` scope ensures any unknown sender, low-confidence prediction, or downstream API timeout routes the `.eml` file to an `Exceptions` folder with structured error logs for human review.