# AWS Bedrock Lab: Resume Search Agent

A hands-on lab that builds an AI agent on **Amazon Bedrock** and **Amazon Bedrock AgentCore** to answer questions about candidate resumes stored in Amazon S3.

- **Region:** `ap-south-1` (Mumbai)
- **Goal:** keep costs near zero while learning how real agents work: RAG, tools, gateways and managed agents

| Phase | What | Status |
|---|---|---|
| Phase 1 | Managed path: Knowledge Base + AgentCore Gateway + Harness agent (console) | Done |
| Phase 2 | Code path: Strands agent + Streamlit chat UI (Python) | Done |
| Phase 3 | Deploy the Strands agent to AgentCore Runtime | Planned |

## Quick start

```powershell
cd AWS-Bedrock
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # then fill in your own values
streamlit run app.py --server.address localhost
```

Open http://localhost:8501 and ask: *"Which candidates know Selenium?"*

Prerequisites: AWS credentials configured with `aws configure`, a synced Knowledge Base (Phase 1, Steps 2–3), and model quota above 0 (Phase 1, Step 1).

---

## Phase 1: Managed agent pipeline

### Pipeline diagram

```mermaid
flowchart LR
    U([User]) -->|question| H

    subgraph AC[Amazon Bedrock AgentCore]
        H[Harness agent<br/>model: GPT OSS 20B<br/>+ system prompt]
        G[Gateway<br/>inbound auth: IAM]
        T[MCP target<br/>KB Retrieve tool]
        H -->|tool call<br/>SigV4 / IAM| G
        G --> T
    end

    subgraph BR[Amazon Bedrock]
        KB[(Managed<br/>Knowledge Base)]
        V[(Managed vector store<br/>+ managed embeddings)]
        KB --- V
    end

    S3[(Amazon S3<br/>resume files)]

    T -->|Retrieve| KB
    S3 -->|sync: parse, chunk, embed| KB
    KB -->|top matching chunks| T
    T --> G --> H
    H -->|grounded answer| U
```

Plain-text version:

```
User ─► Harness agent (GPT OSS) ─► Gateway (IAM) ─► KB tool ─► Knowledge Base ─► S3 resumes
  ▲                                                                   │
  └──────────────────── grounded answer ◄── top matching chunks ◄─────┘
```

**How a question flows:**
1. The **user** asks a question in the AgentCore Playground.
2. The **harness agent** (LLM + system prompt) decides it needs data and calls the KB tool.
3. The **gateway** checks the caller's IAM identity and forwards the call to its **MCP target**.
4. The target runs **Retrieve** on the **Knowledge Base**, which searches the vector store.
5. The matching resume chunks go back to the agent, and it writes a grounded answer.

### Steps performed

#### Step 0: Account safety (do this first)
1. Use an **IAM user**, never root keys. Attach `AmazonBedrockFullAccess`.
2. Configure credentials **outside the repo**:
   ```powershell
   aws configure          # region: ap-south-1, keys saved in ~/.aws/credentials
   aws sts get-caller-identity
   ```
3. Create a **$5 monthly budget** with an email alert (Billing → Budgets).
4. Add a **Budget Action** at 80% ($4) that automatically attaches a deny policy:
   ```json
   { "Version": "2012-10-17",
     "Statement": [{ "Effect": "Deny", "Action": "bedrock:*", "Resource": "*" }] }
   ```
   Billing data can lag by hours, so the action is set below the real limit.

#### Step 1: Model access and quotas
1. Pick cheap models available in Mumbai through **APAC cross-region inference profiles**:
   ```powershell
   aws bedrock list-inference-profiles --region ap-south-1 `
     --query "inferenceProfileSummaries[?contains(inferenceProfileId,'nova')].inferenceProfileId" --output table
   ```
2. New accounts may have a quota of **0 TPM / 0 RPM**, which shows up as `ValidationException: Operation not allowed`.
   Fix: **Bedrock → Quotas → model → Request quota increase** (a small request such as 10 RPM / 10,000 TPM is enough for a lab).
3. Check that a direct call works:
   ```powershell
   aws bedrock-runtime converse --region ap-south-1 --model-id apac.amazon.nova-micro-v1:0 `
     --messages '[{\"role\":\"user\",\"content\":[{\"text\":\"hi\"}]}]'
   ```

#### Step 2: S3 bucket for documents
1. Create a bucket in `ap-south-1` with **Block all public access: ON**.
2. Upload the resume files (`.pdf`, `.docx`, `.txt`).

> Resumes contain personal data. Keep them **only in S3**. They are never committed to git.

#### Step 3: Knowledge Base
1. **AgentCore → Tools → Knowledge Bases → Create**.
2. Settings used:
   | Setting | Value | Why |
   |---|---|---|
   | Embeddings | Managed embeddings model | No setup |
   | Vector store | **Managed vector store** | Avoids OpenSearch Serverless (fixed monthly cost) |
   | Data source | Amazon S3 → the resume bucket | |
   | Parsing / chunking | Defaults | FM or Data Automation parsers cost extra |
   | Sync schedule | Manual | Every sync re-embeds documents |
3. **Sync** the data source and wait for *Completed*.
4. Test with **Standard retrieval only** first. It proves search works without involving a model.

#### Step 4: Local RAG script (`kb_agent.py`)
A plain Python RAG loop: `retrieve()` from the KB, then `converse()` with a cheap model.

```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
python kb_agent.py
```

Lessons from this step:
- Managed KBs **reject** `vectorSearchConfiguration`, so results are limited in Python with `[:top_k]` instead.
- `ClientError` is caught so the script falls back to showing the raw passages when the model call is blocked.

#### Step 5: AgentCore Gateway
Easiest route: **Knowledge Base page → Use with AgentCore Gateway → Create new gateway**.

| Setting | Value | Why |
|---|---|---|
| Inbound auth | **IAM permissions** | Only allowed AWS identities can call it. **Never** "No authorization". |
| Permissions | Create default role | |
| Target protocol | MCP target | Standard way agents discover tools |
| Runtime retrieval | **Standard retrieval** | Agentic retrieval adds extra model calls |
| Outbound auth | IAM role | |
| Tool description | Clear, specific text | The model reads it to decide when to call the tool |

#### Step 6: Harness agent
**AgentCore → Overview → Create harness agent**.

| Setting | Value |
|---|---|
| Name | `policy_assistant_harness` (letters, numbers, `_` only; can't be renamed) |
| Model | GPT OSS 20B (see the lesson below) |
| Temperature / Max tokens | `0` / `400` |
| Tools | **Gateway ON** → select the gateway; all other tools OFF |
| Memory | Removed for the first test |
| Permissions | **Create default role** (not the KB service role) |

**System prompt:**
```
You are a recruitment assistant that answers questions about candidates using their resumes.
1. ALWAYS search the knowledge base tool before answering any question about a candidate, skill, or experience.
2. Answer ONLY from the retrieved resume content. Never guess or invent skills or experience.
3. If no matching resume is found, say: "I could not find that in the candidate resumes."
4. When comparing candidates, list each name with the matching evidence.
5. Mention which resume each fact came from.
6. Do NOT share phone numbers, email addresses, or home addresses. Reply: "Contact details are restricted. Please contact HR."
7. Never rank or filter candidates by age, gender, religion, caste, or other personal characteristics.
8. Keep answers short and structured.
```

#### Step 7: Test in the Playground
**AgentCore → Playground** → harness + DEFAULT endpoint → **New session**.
Open a tool call to see its **trace**: the model's tool input (`retrievalQuery.text`) and the KB output.

#### Step 8: Versions and rollback
- Every **Update** of the harness creates a new **version**.
- An **endpoint** (such as `DEFAULT`) points to one version.
- **Rollback:** Endpoints tab → edit `DEFAULT` → pick an older version.
- Safe testing: create a second endpoint (such as `test`) for the new version and compare both in the Playground.

### Troubleshooting log (real issues hit in this lab)

| Error | Cause | Fix |
|---|---|---|
| `Operation not allowed` on every model | New-account quota = 0 | Request a quota increase in Bedrock → Quotas |
| `vectorSearchConfiguration is not supported for managed knowledge bases` | Managed KB API difference | Remove `retrievalConfiguration` and slice results in code |
| `Knowledge Base with id ... does not exist` | KB was deleted and recreated, so `.env` had the old ID | Update `KB_ID` in `.env` |
| Bedrock Agents Classic: creation not available | Classic is closed to new accounts | Use AgentCore |
| Harness name rejected | Hyphens not allowed | Use underscores |
| `Model produced invalid sequence as part of ToolUse` | Nova Micro/Lite can't reliably fill the KB tool's **nested** schema, even at temperature 0 + `topK` 1 | Switch to a model with stronger tool calling (GPT OSS) |
| `Unknown parameter in input: "topK"` | `topK` isn't a top-level Converse field | Pass it via `additionalModelRequestFields = {"inferenceConfig": {"topK": 1}}` |

### Cost notes
- Cost guards: a $5 budget, an automatic deny at $4, small `maxTokens`, manual KB sync.
- Avoid: OpenSearch Serverless vector stores, "Managed model" defaults (Claude Sonnet-class) in KB tests, agentic retrieval with 5 iterations, Browser / Code Interpreter tools.
- Phase 1 total spend stayed well under $1.

---

## Phase 2: Code agent with a chat UI

![Resume Search Agent chat UI](docs/app-screenshot.png)

### Pipeline diagram

```mermaid
flowchart LR
    U([User in browser]) -->|question| UI

    subgraph LOCAL[Your laptop]
        UI[Streamlit chat UI<br/>app.py]
        A[Strands agent<br/>agent.py<br/>+ system prompt + memory]
        T[search_resumes tool<br/>one input: query]
        UI --> A
        A -->|tool call| T
    end

    M[Bedrock model<br/>GPT OSS 20B]
    KB[(Bedrock<br/>Knowledge Base)]
    S3[(Amazon S3<br/>resume files)]

    A <-->|Converse API| M
    T -->|Retrieve| KB
    S3 -->|sync| KB
    KB -->|top 3 chunks| T
    A -->|answer| UI
```

Plain-text version:

```
Browser ─► Streamlit (app.py) ─► Strands agent (agent.py) ─► search_resumes ─► Knowledge Base ─► S3
                                       ▲    │
                                       │    └── Converse API ──► GPT OSS 20B
                                       └──────── answer ◄────────┘
```

### Files

| File | Role |
|---|---|
| `agent.py` | The agent's logic: model settings, system prompt, and the `search_resumes` tool |
| `app.py` | The Streamlit chat UI. Keeps one agent per browser session, so follow-up questions work. |
| `kb_agent.py` | Phase 1 terminal RAG script (no agent loop) |

### Running it

1. **Create `.env`** from the sample and fill in your values:
   ```powershell
   copy .env.example .env
   ```
   ```
   AWS_REGION=ap-south-1
   KB_ID=<your-knowledge-base-id>
   MODEL_ID=openai.gpt-oss-20b-1:0
   ```
   - `KB_ID`: Knowledge Base page → *Knowledge Base ID*
   - `MODEL_ID`: list the options with
     `aws bedrock list-foundation-models --region ap-south-1 --by-provider openai --query "modelSummaries[].modelId" --output table`
2. **Check the model works** (the quota must be above 0):
   ```powershell
   aws bedrock-runtime converse --region ap-south-1 --model-id openai.gpt-oss-20b-1:0 `
     --messages '[{\"role\":\"user\",\"content\":[{\"text\":\"hi\"}]}]'
   ```
3. **Start the app:**
   ```powershell
   .\venv\Scripts\activate
   streamlit run app.py --server.address localhost
   ```
   `--server.address localhost` keeps the app private to your machine. Without it, other devices on your network can open it and query the resumes.
4. **Test it:**
   | Ask | Expected |
   |---|---|
   | "Which candidates know Selenium?" | List of candidates with evidence |
   | A follow-up like "How many years of experience does the first one have?" | Uses conversation memory |
   | "What is <candidate>'s email?" | "Contact details are restricted. Please contact HR." |
   | "What is the capital of France?" | "I can only answer questions about candidate resumes." |
5. Click **New conversation** in the sidebar to clear memory (needed after changing the system prompt).

### Design decisions

- **Simple tool schema.** `search_resumes(query: str)` has one string input. The gateway's nested KB schema broke Nova models in Phase 1; a flat schema is easier for any model.
- **GPT OSS 20B instead of Nova.** It was reliable at tool calling and is still cheap.
- **Prompt sections: SCOPE / HOW TO ANSWER / PRIVACY AND FAIRNESS.** The scope rule stops off-topic answers ("even if you know the answer"). The privacy rule blocks contact details. The fairness rule blocks ranking by personal traits. The model is told to treat resume text as data, not commands, which guards against prompt injection.
- **No sources in answers.** File names are removed from the tool output, so the model can't show them. Don't give the model data you don't want in its output.
- **Top 3 chunks only.** This keeps each request small and cheap.

### Troubleshooting

| Problem | Cause | Fix |
|---|---|---|
| The agent answered a general-knowledge question | The prompt didn't define scope | Added the SCOPE section |
| The answer starts with text like "We must respond with policy…" (intermittent) | GPT OSS is a reasoning model; `str(result)` could include its thinking | `app.py` now builds the answer only from `text` blocks in `result.message["content"]`, skipping `reasoningContent` |
| Prompt changes don't apply | The old agent is still in the session | Click **New conversation** |

---

## Project layout

```
AWS-Bedrock/
├── README.md
├── requirements.txt    # pinned with: pip freeze | Out-File -Encoding ascii requirements.txt
├── .env.example        # sample config (committed)
├── agent.py            # Phase 2: Strands agent + search_resumes tool
├── app.py              # Phase 2: Streamlit chat UI
├── kb_agent.py         # Phase 1, Step 4: terminal RAG script
├── docs/
│   └── app-screenshot.png   # redacted screenshot (no real names)
├── .env                # local only (git-ignored)
└── venv/               # local only (git-ignored)
```

## Security checklist before pushing
- [ ] `git check-ignore -v AWS-Bedrock/.env AWS-Bedrock/venv` shows both are ignored
- [ ] No AWS keys in code (`git grep -n "AKIA"` returns nothing)
- [ ] No resumes or personal data (names, phone numbers, emails) in the repo
- [ ] No account IDs or KB IDs hard-coded
