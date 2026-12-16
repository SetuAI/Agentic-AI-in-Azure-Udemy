# Brand Guardian: Azure-Based Multi-Modal Compliance

**Give it a YouTube link. It listens to what is said, reads what is shown on screen, checks both against your rulebooks, and returns a PASS / FAIL compliance report.**

**Azure Video Indexer** turns the video into a transcript and on-screen text (OCR). **Azure AI Search** finds the rules that matter for that video. **Azure OpenAI** judges the video against those rules. **LangGraph** runs the steps in order, and you can start an audit from the terminal or through a **FastAPI** endpoint.

![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-2--node%20workflow-1C3C3C)
![Azure Video Indexer](https://img.shields.io/badge/Azure-Video%20Indexer-0078D4)
![Azure AI Search](https://img.shields.io/badge/Azure-AI%20Search-0078D4)
![Azure OpenAI](https://img.shields.io/badge/Azure-OpenAI-412991)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20API-009688?logo=fastapi&logoColor=white)

[![Architecture: entry points (main.py and FastAPI), LangGraph orchestration (video processor, retrieval engine, compliance auditor), Azure services (Blob Storage, Video Indexer, AI Search), and external intelligence and observability (YouTube, Azure OpenAI, Application Insights, LangSmith)](docs/architecture/architecture.png)](docs/architecture/architecture.png)

<sub>*The architecture at a glance. Click to see it full size; the [Architecture](#%EF%B8%8F-architecture) section walks through it.*</sub>

---

## Contents

| | Section | You will learn |
|---|---|---|
| 🧭 | [The problem](#-the-problem) | Why checking video ads by hand is slow |
| 💡 | [The idea](#-the-idea) | What "multi-modal" means here |
| 🏗️ | [Architecture](#%EF%B8%8F-architecture) | Which part connects to which |
| 🔁 | [The pipeline, end to end](#-the-pipeline-end-to-end) | What happens to one video, step by step |
| 📚 | [The rulebooks](#-the-rulebooks) | What the auditor checks against |
| ☁️ | [Azure services](#%EF%B8%8F-azure-services) | What each service does |
| 🚀 | [Step-by-step setup](#-step-by-step-setup) | From zero to a first audit |
| 🎬 | [Run an audit](#-run-an-audit) | Terminal and API |
| 📈 | [Observability](#-observability) | Application Insights and LangSmith |
| 📁 | [Project layout](#-project-layout) | What every file does |
| 🔧 | [Troubleshooting](#-troubleshooting) | Common problems and fixes |
| 🧱 | [Limits and next steps](#-limits-and-next-steps) | What is not done yet |

---

## 🧭 The problem

A brand pays influencers and agencies to make video ads. Before a video goes live, someone has to check it:

- Is the paid partnership **disclosed**, clearly and in the video itself?
- Does it make **claims** that would need proof the brand doesn't have?
- Does it fit the **ad specs** of the platform?

That person has to watch every video, remember every rule, and write up the findings. It is slow, and two reviewers may disagree.

## 💡 The idea

A video carries information in more than one form, so reading the transcript alone is not enough:

| What is in the video | How we get it | Example of what it catches |
|---|---|---|
| **Speech** | Video Indexer speech-to-text | "This is guaranteed to work" |
| **On-screen text** | Video Indexer OCR | A small `#ad` label, or a claim shown but never spoken |

Both become text. From there it is **RAG** (retrieval-augmented generation): find the most relevant rules, then ask the model to judge the video against *those rules* rather than its general knowledge.

---

## 🏗️ Architecture

The diagram at the top shows the full design. This is the same system as the code runs it:

```mermaid
flowchart LR
    subgraph entry["Entry points"]
        CLI["main.py<br/>(terminal)"]
        API["FastAPI<br/>POST /audit"]
    end

    subgraph graph1["LangGraph workflow"]
        IDX["indexer node<br/>download, upload, extract"]
        AUD["auditor node<br/>retrieve rules, judge"]
        IDX -- "transcript + OCR" --> AUD
    end

    subgraph azure["Azure"]
        VI["Video Indexer<br/>speech-to-text + OCR"]
        BLOB["Blob Storage<br/>(linked to Video Indexer)"]
        SEARCH["AI Search<br/>rulebook chunks"]
        AOAI["Azure OpenAI<br/>chat + embeddings"]
    end

    YT["YouTube"]
    PDF["Rulebook PDFs"]
    REPORT["PASS / FAIL report"]

    CLI --> IDX
    API --> IDX
    YT -- "yt-dlp" --> IDX
    IDX <--> VI
    VI --- BLOB
    PDF -- "index_documents.py (once)" --> SEARCH
    AUD <--> SEARCH
    AUD <--> AOAI
    AUD --> REPORT
```

**Reading the two diagrams together**

- **Both entry points run the same graph.** `main.py` calls the LangGraph workflow directly; it does not need the API server running.
- **"Retrieval Engine" and "Compliance Auditor" are one node in the code**, `audit_content_node`: it retrieves first, then judges.
- **Blob Storage is used through Video Indexer.** Our code uploads the file to Video Indexer, which keeps its media in the storage account linked to it. The code never calls Blob Storage itself.

---

## 🔁 The pipeline, end to end

### Once: build the knowledge base

```
backend/data/*.pdf ─► PyPDFLoader ─► chunks (1,000 chars, 200 overlap) ─► embeddings ─► Azure AI Search
     2 PDFs             31 pages              37 chunks                 text-embedding-3-small
```

### Every audit

| # | Step | Where | What happens |
|---|---|---|---|
| 1 | **Download** | `indexer` | `yt-dlp` saves the YouTube video to a temporary file |
| 2 | **Upload** | `indexer` | The file goes to Video Indexer as a private video; the local copy is deleted |
| 3 | **Wait** | `indexer` | Checks every 30 seconds until Video Indexer has finished |
| 4 | **Extract** | `indexer` | Keeps the transcript, the on-screen text and the duration |
| 5 | **Retrieve** | `auditor` | Searches with the transcript + OCR text and takes the **3 best rule chunks** (hybrid: keyword + vector) |
| 6 | **Judge** | `auditor` | The chat model, at temperature 0, compares the video with those rules and answers in JSON |
| 7 | **Report** | `auditor` | Returns a status, a list of violations and a summary |

### What flows through the graph

Both nodes read and write one shared state, `VideoAuditState` in [`state.py`](backend/src/graph/state.py):

| Field | Filled by | Holds |
|---|---|---|
| `video_url`, `video_id` | the caller | Which video to audit |
| `transcript`, `ocr_text`, `video_metadata` | `indexer` | What was said, what was shown, the duration |
| `compliance_results` | `auditor` | Violations, each with a category, severity and description |
| `final_status`, `final_report` | `auditor` | `PASS` or `FAIL`, and the summary |
| `errors` | either | What went wrong, if anything |

`compliance_results` and `errors` use `operator.add`, so new items are **appended** instead of replacing what is already there.

---

## 📚 The rulebooks

| File in `backend/data/` | What it is | Pages | Chunks | Rules it brings |
|---|---|---:|---:|---|
| `1001a-influencer-guide-508_1.pdf` | *Disclosures 101 for Social Media Influencers*, US Federal Trade Commission, November 2019 | 8 | 11 | When and how to disclose a paid relationship; no made-up claims |
| `youtube-ad-specs.pdf` | *YouTube Ad Specs in 2025*, a blog article by Mega Digital | 23 | 26 | Length, resolution, aspect ratio and text limits for 6 ad formats |

**Use your own rules:** put your PDFs in `backend/data/` and run the indexing script again. No code changes needed. Running it again **adds** chunks, so use a new index name (or delete the old index) to avoid duplicates.

The documents belong to their publishers and are included for teaching. This project is a demo, not legal advice.

---

## ☁️ Azure services

| Service | Job in this project | Signs in with |
|---|---|---|
| **Azure Video Indexer** | Speech-to-text and OCR | Your Azure login (`DefaultAzureCredential`) |
| **Azure Blob Storage** | Holds Video Indexer's media | Linked to the Video Indexer account |
| **Azure AI Search** | Stores and searches the rule chunks | API key |
| **Azure OpenAI** | Chat model for judging, `text-embedding-3-small` for search | API key |
| **Application Insights** (optional) | Logs and traces from the API | Connection string |

**LangSmith** (optional, not an Azure service) records every graph step, prompt and model answer.

---

## 🚀 Step-by-step setup

### 1. What you need

- Python 3.12 or newer, and [uv](https://docs.astral.sh/uv/)
- The [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) and an Azure subscription

### 2. Install

```bash
git clone https://github.com/SetuAI/Agentic-AI-in-Azure-Udemy.git
cd "Agentic-AI-in-Azure-Udemy/Azure based multi modal compliance"
uv sync
```

### 3. Create the Azure resources

In the [Azure portal](https://portal.azure.com), in one resource group:

1. **Azure OpenAI**, with two deployments:
   - a chat model, for example `gpt-4o`
   - an embedding model, with the deployment named exactly **`text-embedding-3-small`** (the auditor uses this name directly)
2. **Azure AI Search**. The index is created for you in step 6.
3. **Storage account**, for Video Indexer.
4. **Azure Video Indexer**, linked to that storage account. Your own user needs the **Contributor** role on it, because the code asks Azure for an access token on your behalf.
5. **Application Insights** (optional).

### 4. Fill in the settings

```bash
cp .env.example .env
```

| Setting | Where to find it |
|---|---|
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` | Azure OpenAI → Keys and Endpoint |
| `AZURE_OPENAI_API_VERSION` | A REST API version such as `2024-12-01-preview`, not a model version |
| `AZURE_OPENAI_CHAT_DEPLOYMENT` | The name **you** gave the chat deployment |
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | `text-embedding-3-small` |
| `AZURE_SEARCH_ENDPOINT` | AI Search → Overview → Url |
| `AZURE_SEARCH_API_KEY` | AI Search → Keys → an **admin** key (the script creates an index) |
| `AZURE_SEARCH_INDEX_NAME` | Any name you like, for example `brand-guardian-rules` |
| `AZURE_VI_NAME`, `AZURE_VI_ACCOUNT_ID`, `AZURE_VI_LOCATION` | Video Indexer → Overview. Location is the short form, such as `eastus` |
| `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP` | Video Indexer → Overview |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Application Insights → Overview. Leave empty to switch it off |
| `LANGCHAIN_*` | [LangSmith](https://smith.langchain.com) → Settings. Optional |
| `AZURE_STORAGE_CONNECTION_STRING` | Not read by the code today; can stay empty |

`.env` is git-ignored. Never commit it.

### 5. Sign in to Azure

```bash
az login
```

### 6. Build the knowledge base (once)

```bash
uv run python backend/scripts/index_documents.py
```

It should end with `Total chunks indexed: 37`. [`explanation.txt`](backend/scripts/explanation.txt) goes through the output line by line.

---

## 🎬 Run an audit

Most of the time is spent waiting for Video Indexer, so start with a short video. Only audit videos you have the right to download.

### Option A: the terminal

```bash
uv run python main.py
```

The video is set in `main.py` (`"video_url"`); change it there to audit another one. The report looks like this (illustrative):

```
=== COMPLIANCE AUDIT REPORT ===
Video ID:    vid_ce6c43bb
Status:      FAIL

[ VIOLATIONS DETECTED ]
- [CRITICAL] Claim Validation: The video promises guaranteed results without proof.

[ FINAL SUMMARY ]
The video makes an absolute claim that would need evidence.
```

### Option B: the API

```bash
uv run uvicorn backend.src.api.server:app --reload
```

```bash
curl -X POST http://localhost:8000/audit \
  -H "Content-Type: application/json" \
  -d '{"video_url": "https://youtu.be/<video-id>"}'
```

| Endpoint | What it does |
|---|---|
| `POST /audit` | Runs an audit and answers when it has finished |
| `GET /health` | `{"status": "healthy", "service": "Brand Guardian AI"}` |
| `GET /docs` | Try the API in the browser |

The response (illustrative):

```json
{
  "session_id": "ce6c43bb-c71a-4f16-a377-8b493502fee2",
  "video_id": "vid_ce6c43bb",
  "status": "FAIL",
  "final_report": "The video makes an absolute claim that would need evidence.",
  "compliance_results": [
    {
      "category": "Claim Validation",
      "severity": "CRITICAL",
      "description": "The video promises guaranteed results without proof."
    }
  ]
}
```

> **`FAIL` can also mean the audit could not run.** If the download or the indexing fails, the status is still `FAIL`, and the report says *"Audit skipped because video processing failed (No Transcript)."* Read `final_report` before treating it as a violation.

---

## 📈 Observability

- **Application Insights:** [`telemetry.py`](backend/src/api/telemetry.py) starts it for the API when the connection string is set. Without one, the API runs as normal and logs that telemetry is disabled.
- **LangSmith:** set `LANGCHAIN_TRACING_V2=true` and your key to see each node, its inputs, the prompt and the model's raw answer.

---

## 📁 Project layout

```
main.py                         run one audit from the terminal
pyproject.toml, uv.lock         dependencies, with exact versions locked
.env.example                    every setting, without values

backend/
  data/                         the two rulebook PDFs
  scripts/
    index_documents.py          PDFs -> chunks -> embeddings -> AI Search
    explanation.txt             what that script's output means
  src/
    graph/
      state.py                  what flows through the graph
      nodes.py                  the indexer and the auditor
      workflow.py               connects them: START -> indexer -> auditor -> END
    services/
      video_indexer.py          YouTube download and Video Indexer calls
    api/
      server.py                 FastAPI: /audit and /health
      telemetry.py              switches on Application Insights
  Dockerfile                    empty placeholder

azure_functions/                empty placeholders for a serverless version
docs/architecture/              the architecture diagram
```

---

## 🔧 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Failed to get Azure Token` | Run `az login`, and check you are on the right subscription |
| `Failed to get VI Account Token` | Wrong subscription, resource group or `AZURE_VI_NAME`, or your user lacks Contributor on the Video Indexer account |
| `YouTube Download Failed` | The video is private, age-restricted or blocked, or YouTube changed something: `uv lock --upgrade-package yt-dlp && uv sync` |
| `Please provide a valid YouTube URL` | Only `youtube.com` and `youtu.be` links are accepted |
| `Status: None... waiting 30s`, forever | Video Indexer is returning an error instead of a state. Check `AZURE_VI_ACCOUNT_ID` and `AZURE_VI_LOCATION` |
| `404` from Azure OpenAI | A deployment name in `.env` doesn't exist, or the embedding deployment is not named `text-embedding-3-small` |
| `No module named 'backend'` | Run the commands from this folder, not from inside `backend/` |

---

## 🧱 Limits and next steps

A teaching project, kept small on purpose. Good exercises for taking it further:

| Today | Next step |
|---|---|
| Only speech and on-screen text are checked | Send key frames to a vision model, to catch logos, products and gestures |
| Only the duration reaches the model, not resolution or aspect ratio | Pass the file's details on, so the ad-spec rules can be checked properly |
| The whole transcript is one search query, and 3 chunks come back | Search per claim or per scene; long transcripts can also exceed the embedding model's input limit |
| Violations have no timestamps | Video Indexer returns them; keep them in `extract_data` |
| The model is asked for JSON in the prompt | Use structured output, so the shape is guaranteed |
| `/audit` blocks the server until the audit ends | Return a job ID at once and run the audit in the background |
| Every audit uses the same temporary file name | Use one name per session, so audits can run side by side |
| A technical failure is reported as `FAIL` | Add an `ERROR` status and return `errors` from the API |
| Waiting for Video Indexer has no time limit | Add a timeout |
| API requests are not traced individually, because `FastAPI` is imported before telemetry starts | Call `setup_telemetry()` before that import |
| `Dockerfile` and `azure_functions/` are empty | Fill them in and deploy |

**Cost:** Video Indexer bills per minute of video, Azure OpenAI per token, and AI Search per hour on paid tiers, even when idle. Delete the resource group when you are done.
