# TruthLens — AI Fact-Checking Agent

Automated fact verification for marketing documents. Upload a PDF → get a claim-by-claim verdict backed by live web search.

## How It Works

1. **Extract** — LLM or numbered-list parser reads the PDF and identifies verifiable claims
2. **Search** — Tavily fetches live web evidence for each claim (parallel workers)
3. **Verdict** — LLM or fast Tavily mode flags each claim **Verified**, **Inaccurate**, or **False**

## Batch architecture (up to 500 claims)

Large scans use **background jobs** — no long HTTP timeout.

```
POST /api/jobs          → upload PDF, returns job_id immediately
POST /api/jobs/claims   → JSON list of claims, returns job_id
GET  /api/jobs/{id}     → poll progress (completed/total, live counts)
```

- **500 claims max** per job (`MAX_CLAIMS` in `.env`)
- **8 parallel workers** by default (`JOB_CONCURRENCY`)
- Fast mode: ~2–4 min for 500 claims (Tavily only)

## Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | React + Vite, deploy on Vercel |
| Backend | FastAPI (Python), deploy on Render |
| PDF Parsing | PyMuPDF (fitz) |
| Claim Extraction & Verdict | SambaNova (DeepSeek), OpenAI, Anthropic, or Gemini |
| Live Web Search | Tavily Search API |

## Project Structure

```
truthlens/
├── backend/
│   ├── main.py
│   ├── ai_client.py      # Multi-provider LLM (anthropic | openai | gemini)
│   ├── extractor.py
│   ├── verifier.py
│   ├── requirements.txt
│   └── .env.example
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js
│   └── src/
│       ├── main.jsx
│       ├── App.jsx
│       └── index.css
└── README.md
```

## Local Setup

### Backend

```bash
cd truthlens/backend
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
# Add at least one AI key + TAVILY_API_KEY to .env
uvicorn main:app --reload --port 8000
```

### Frontend

```bash
cd truthlens/frontend
npm install
echo "VITE_API_URL=http://localhost:8000" > .env.local
npm run dev
```

Open http://localhost:5173

## API Keys

| Variable | Purpose |
|----------|---------|
| `TAVILY_API_KEY` | **Required** — live web search ([tavily.com](https://app.tavily.com)) |
| `ANTHROPIC_API_KEY` | Claude ([console.anthropic.com](https://console.anthropic.com)) |
| `OPENAI_API_KEY` | ChatGPT / GPT-4o ([platform.openai.com](https://platform.openai.com)) |
| `GOOGLE_API_KEY` or `GEMINI_API_KEY` | Gemini ([aistudio.google.com](https://aistudio.google.com)) |

Set `AI_PROVIDER` to `sambanova`, `openai`, `anthropic`, or `gemini`, or use `auto` (default) to pick the first key found (SambaNova → Anthropic → OpenAI → Gemini).

### SambaNova (DeepSeek)

```env
AI_PROVIDER=sambanova
SAMBANOVA_API_KEY=your_uuid_key_here
SAMBANOVA_MODEL=Meta-Llama-3.3-70B-Instruct
VERIFY_AI_PROVIDER=sambanova
```

Uses the OpenAI-compatible endpoint: `https://api.sambanova.ai/v1/chat/completions`

## Deployment

### Backend → Render

1. Push `truthlens/backend/` to GitHub
2. New Web Service on Render
3. Build: `pip install -r requirements.txt`
4. Start: `uvicorn main:app --host 0.0.0.0 --port $PORT`
5. Env vars: at least one AI key + `TAVILY_API_KEY`

### Frontend → Vercel

1. Import `truthlens/frontend/` on Vercel
2. Env: `VITE_API_URL=https://your-api.onrender.com`
3. Deploy

## Testing

Create a trap PDF with false claims (e.g. "Apple was founded in 1990", "Global population is 5 billion") and confirm TruthLens flags them as **False** or **Inaccurate** with correct facts.

## Notes

- PDF text is truncated to 12,000 characters to avoid token limits
- Each claim takes ~4–6 seconds; 10 claims ≈ 50 seconds total
- Render free tier cold starts can add 30–50 seconds on first request
- Tavily `search_depth="advanced"` and `include_answer=True` improve verdict quality
