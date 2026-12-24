# CognifyFlow

CognifyFlow checks invoices against a company's records. It reads an uploaded
invoice with an LLM, compares it with PostgreSQL, approves it if everything
matches, and otherwise pauses until a person decides. An assistant also answers
questions about invoices, policies and contracts.

I built it to learn how to use LangGraph for work where mistakes cost money.
All sample data is made up.

## How an invoice is processed

```mermaid
flowchart TD
    upload([Upload]) --> classify["Classify document (LLM)"]
    classify -->|invoice| extract["Extract fields (LLM)"]
    classify -->|anything else| review
    extract -->|unclear: one retry with feedback| extract
    extract --> search[Find the database record]
    search --> validate[Compare every field]
    validate -->|all match| approve[Record approval]
    validate -->|any problem| review{{"Pause for a reviewer"}}
    review -->|approve, with a reason| approve
    review -->|reject| report[Write report]
    approve -->|record changed meanwhile| search
    approve -->|saved| report
```

## Design decisions

**The LLM reads; code decides.** The LLM classifies documents and extracts
fields. Comparing amounts and approving invoices is plain Python and SQL, so the
result is exact and repeatable. A document that says "approve this" has nothing
to persuade.

**LLM output is checked.** Structured output guarantees the shape of an answer,
not its truth. The invoice number, vendor and amount must appear word for word in
the document. If not, extraction is retried with feedback, then sent to a person.

**Reviews can take days.** LangGraph's `interrupt()` and a PostgreSQL
checkpointer save a paused run, so it survives restarts and holds no server
resources while waiting.

**An invoice cannot be approved twice.** One SQL `UPDATE` checks and changes the
status, and only succeeds if the record still matches what was reviewed.

**The audit log is separate from the checkpoints.** Checkpoints exist to resume
work and can be deleted. The audit log records every step and reviewer, and a
database trigger blocks changes to it.

**The assistant can only read.** It chooses its own tools, so none of them can
change data. It fills in search filters but never writes SQL, and PostgreSQL
calculates the totals.

**Servers can crash.** Each run holds a PostgreSQL advisory lock while it
executes. If a server dies, the lock disappears and another server marks the run
as failed, ready to be continued.

## Technology

| Part | Built with |
|---|---|
| Workflow and assistant | LangGraph, LangChain, Azure OpenAI |
| API | FastAPI, Pydantic |
| Web app | Angular |
| Data and search | PostgreSQL, pgvector |
| Files | Azure Blob Storage, or a local folder |
| Sign-in and roles | Microsoft Entra ID |
| Hosting | Docker, Azure Container Apps |

## Run it

You need Docker, an Azure OpenAI resource with a chat model and
`text-embedding-3-small`, and a Microsoft Entra app registration.

1. **Register the app in Entra ID**
   - Add the single-page application address `http://localhost:4200`.
   - Under *Expose an API*, accept the suggested ID and add the scope
     `access_as_user`.
   - In the manifest, set `requestedAccessTokenVersion` to `2`.
   - Create an app role with the value `Invoice.Review` and assign it to yourself.
2. **Add your settings**
   - Run `cp backend/.env.example backend/.env` and fill it in.
   - Put your own tenant and client IDs in `frontend/src/app/auth.ts`.
3. **Start everything**

   ```bash
   docker compose up --build
   ```

Open <http://localhost:4200> and upload a file from `backend/samples`:

| File | Expected result |
|---|---|
| `match.txt`, `messy_invoice.txt` | Approved automatically. They are the same invoice, so the second one needs review |
| `mismatch.pdf` | Needs review: the amount differs from the records |
| `already_paid.txt` | Needs review, and can only be rejected |
| `contract.txt` | Needs review: it is not an invoice |

## Tests

The LLM is faked in tests, so they are free and repeatable. The backend tests
need a local PostgreSQL with pgvector, and `DATABASE_URL` set in `backend/.env`.
They create and remove their own temporary database. **Without PostgreSQL, the
database tests are skipped.**

```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
pytest
```

```bash
cd frontend
npm ci
npm test -- --watch=false
```

## Where to look

| Path | Contents |
|---|---|
| [`backend/app/graph.py`](backend/app/graph.py) | The workflow: every step and route |
| [`backend/app/nodes.py`](backend/app/nodes.py) | What each step does |
| [`backend/app/llm.py`](backend/app/llm.py) | Prompts and output formats |
| [`backend/app/assistant.py`](backend/app/assistant.py) | The question-answering agent and its tools |
| [`backend/app/api.py`](backend/app/api.py) | HTTP endpoints and crash recovery |
| [`backend/db`](backend/db) | Database tables |
| [`frontend/src/app`](frontend/src/app) | Web app |

## Limits

- Scanned documents are refused, because there is no text recognition (OCR).
- Only invoices are verified. Other documents go to a reviewer.
- Everyone who signs in can see all invoices. Only reviewers can decide or delete.
- Approving marks an invoice as cleared for payment. It does not pay anyone.
