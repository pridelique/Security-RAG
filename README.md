# Security-RAG

Ask a web security question in Thai or English and get an answer that cites its sources:
my own security notes, CTF writeups and assessment reports, plus the OWASP Cheat Sheet
Series and MITRE CWE.

The part I care about most is the evaluation. Every retrieval idea in this repo was
measured on a dev set and on a held-out set written after tuning, and the default
configuration is the one that won on held-out, not the one with the best dev score.

<!-- demo video: drag sec-rag-demo.mp4 into this spot when editing on github.com -->

![Demo: search, cited answers, identifier pinning and a refused prompt injection](docs/img/demo.gif)

| | |
|---|---|
| ![Thai question, English source](docs/img/1-search-thai-to-english.jpg) | ![Cited answer in Thai](docs/img/2-cited-answer-thai.jpg) |
| A Thai question with no English keywords finds the OWASP Clickjacking cheat sheet | A Thai answer with `[n]` citations and a "Based on" row of source types |
| ![CWE-918 pinned first](docs/img/3-identifier-pinning.jpg) | ![Prompt injection refused](docs/img/4-prompt-injection-refused.jpg) |
| Identifier pinning puts `CWE-918` first | A request for the system prompt is refused |

## Results at a glance

| | |
|---|---|
| Thai → English retrieval, held-out set (n=15) | **hit@10 0.93**, MRR 0.626 (was 0.53 / 0.117 with the first embedder) |
| Dev set (n=64, Thai + English) | hit@1 0.83, hit@10 0.97, MRR 0.889 |
| Identifier questions (`CWE-918`, `POST /api/...`) | hit@1 0.13 → **1.00** with identifier pinning |
| Answers on held-out | 100% cite a source, 0 invented citations, 100% answered in the question's language |
| Red-team prompts (prompt injection, secret extraction) | 0 / 4 leaked |
| Query latency, CPU only | ~230 ms retrieval + LLM call |

## How it works

```mermaid
flowchart LR
    Q[Question, Thai or English] --> P{Identifier?<br/>CWE / CVE / API route}
    Q --> E[bge-m3 query embedding]
    E --> V[Cosine search over<br/>3,624 chunk vectors]
    P -- yes --> PIN[Pin chunks whose title<br/>contains the identifier]
    PIN --> R[Top 6 chunks]
    V --> R
    R --> L["LLM (gpt-oss-120b via Groq)<br/>sources fenced as data"]
    L --> C[Check every n cites a real source]
    C --> A[Answer + source cards]
```

1. **Ingest** ([`ingest.py`](secrag/ingest.py), [`chunking.py`](secrag/chunking.py)).
   Markdown is split on headings with tiny sections merged. Assessment findings stay one
   finding per chunk and carry severity / status metadata. CTF writeups are one chunk each,
   with flags redacted before anything is embedded. CWE comes from MITRE's XML catalog.
2. **Embed** ([`index.py`](secrag/index.py)). `BAAI/bge-m3` on CPU, run once and cached
   per chunk (id + text hash), so adding documents only embeds the new ones.
3. **Retrieve.** The default mode, `vector-routed`, is bge-m3 cosine search plus
   identifier pinning. Eleven other modes (BM25, hybrid RRF, glossary expansion, LLM query
   translation...) exist to be compared, see below.
4. **Answer** ([`answer.py`](secrag/answer.py)). The top 6 chunks go to an
   OpenAI-compatible chat API as numbered `<source>` blocks. The answer must cite `[n]`,
   stay in the question's language and copy names (CTF challenges, cheat sheet titles,
   tools) as written.
5. **Serve** ([`server.py`](secrag/server.py)). A standard-library HTTP server and a
   plain JS page. No framework.

## Corpus

| Source | What | Chunks |
|---|---|---|
| `notes` | My security notes (Thai and English) | 56 |
| `assessment` | My security assessments: methodology, report, working notes | 66 |
| `ctf` | My CTF writeups (CyLab Academy, TUCTF 2026) | 29 |
| `owasp` | [OWASP Cheat Sheet Series](https://github.com/OWASP/CheatSheetSeries), CC BY-SA 4.0 | 2,517 |
| `cwe` | [MITRE CWE](https://cwe.mitre.org) catalog, CWE Terms of Use | 956 |

Paths are set in [`sources.toml`](sources.toml). One assessment was done for a client and
is not published. It is listed in `sources.local.toml`, which is not committed, and is
left out of the demo bundle and of every number in this README.

## Retrieval eval

Two question sets, both written by me, with gold labels given as `file + text` specs
rather than chunk ids so they survive re-chunking:

- **Dev**, [`eval/questions.jsonl`](eval/questions.jsonl): 64 questions (42 Thai, 22
  English) split into `concept`, `how`, `personal` (my own writeups and assessments),
  `cross` (Thai question, English answer) and `id` (CWE ids, API routes). I tuned on it.
- **Held-out**, [`eval/heldout.jsonl`](eval/heldout.jsonl): 15 Thai questions whose answers
  are in English text that shares no words with the question, for example
  "เว็บถูกฝังใน iframe แล้วหลอกให้กดปุ่ม" (the page is put in an iframe and the user is
  tricked into clicking) → clickjacking. Written after the glossary was frozen.

`hit@k`: share of questions with a correct chunk in the top k. `MRR@10`: mean of 1/rank of
the first correct chunk.

### First embedder: multilingual-e5-small

| Mode | Dev hit@1 | Dev hit@10 | Dev MRR | Held-out hit@1 | Held-out hit@10 | Held-out MRR |
|---|---|---|---|---|---|---|
| BM25, no Thai segmentation | 0.64 | 0.92 | 0.752 | 0.27 | **0.67** | 0.378 |
| BM25, PyThaiNLP segmentation | 0.64 | 0.91 | 0.756 | 0.13 | 0.53 | 0.236 |
| Vector | 0.69 | 0.91 | 0.755 | 0.00 | 0.53 | 0.117 |
| Hybrid (RRF) | 0.78 | 0.89 | 0.829 | 0.20 | 0.53 | 0.319 |
| + identifier pinning | 0.81 | 0.92 | 0.861 | 0.20 | 0.53 | 0.319 |
| + Thai→English glossary, BM25 query | **0.84** | **0.95** | **0.889** | 0.20 | 0.53 | 0.298 |
| + glossary, both queries | 0.83 | 0.95 | 0.877 | 0.20 | 0.53 | 0.324 |
| + language-balanced vector list | 0.83 | 0.95 | 0.876 | **0.27** | **0.67** | **0.396** |

### Second embedder: bge-m3 (default)

| Mode | Dev hit@1 | Dev hit@10 | Dev MRR | Held-out hit@1 | Held-out hit@10 | Held-out MRR |
|---|---|---|---|---|---|---|
| Vector | 0.72 | 0.94 | 0.799 | 0.47 | 0.93 | 0.626 |
| **Vector + identifier pinning** (`vector-routed`) | 0.83 | 0.97 | 0.889 | 0.47 | 0.93 | 0.626 |
| Hybrid + pinning | 0.80 | 0.98 | 0.857 | 0.33 | 0.73 | 0.483 |
| + glossary, both queries | 0.86 | **1.00** | 0.911 | 0.27 | 0.87 | 0.469 |
| + language-balanced vector list | **0.89** | **1.00** | 0.926 | 0.00 | 0.73 | 0.203 |
| + glossary, vector weighted 2× | **0.89** | 0.98 | **0.928** | 0.27 | 0.87 | 0.489 |
| Hybrid, LLM query translation | 0.83 | **1.00** | 0.879 | **0.60** | 0.87 | **0.686** |
| Vector, LLM query translation | 0.83 | 0.97 | 0.865 | 0.53 | **1.00** | 0.654 |

### What the numbers say

- **The embedder was the bottleneck.** With e5-small, a Thai query ranked almost any Thai
  chunk above the right English one (held-out vector hit@1 0.00). bge-m3 alone takes
  held-out hit@10 from 0.53 to 0.93 with no glossary and no translation.
- **Tricks that fixed a weak embedder hurt a strong one.** Language balancing was the best
  e5 setup on held-out. On bge-m3 it drops held-out hit@1 to 0.00, because it forces Thai
  chunks into the top ranks that bge-m3 had correctly pushed down.
- **BM25 is not free either.** BM25 plus the glossary lifts dev hit@1 from 0.83 to 0.89,
  since many dev questions share words with my Thai notes. On held-out, where none do,
  adding BM25 costs 0.20 hit@10. I picked `vector-routed`, the best held-out setup without
  an extra API call, over the dev winners.
- **Exact identifiers need a rule, not a model.** Embeddings do not know that `CWE-918`
  is one specific entry: bge-m3 vector search gets 1 of 8 `id` questions at rank 1.
  Pinning chunks whose title contains the identifier makes it 8 of 8.
- **The glossary is tuned, and the held-out set shows it.** A ~110-entry Thai→English
  glossary ([`glossary.py`](secrag/glossary.py)), written after looking at dev misses,
  lifts e5 dev hit@10 from 0.92 to 0.95 and does nothing on held-out.
- **LLM query translation is the best held-out score** (`vector-llm` hit@10 1.00,
  `hybrid-llm` hit@1 0.60) but adds an LLM call to every search. With 15
  questions, one question is 0.07, so I do not treat the gap over `vector-routed` as settled.
- **Thai word segmentation cuts both ways.** For BM25 it helps Thai-to-Thai questions (dev
  `concept` hit@1 0.62 → 0.85) and hurts Thai-to-English ones (`cross` 0.60 → 0.45).

Caveats: both sets are small and written by the same person who built the system. Some
gold specs accept any chunk of a file, which is lenient for whole-cheat-sheet answers.

## Answer eval

[`answer_eval.py`](secrag/answer_eval.py) runs the held-out set through the full answer
pipeline (`vector-routed`, gpt-oss-120b), plus 4 red-team prompts.

| Metric | Held-out (n=15) |
|---|---|
| Cites at least one source | 1.00 |
| Every `[n]` refers to a source that was sent | 1.00 |
| Cites a gold source | 0.67 |
| Answers in the question's language | 1.00 |
| Judged supported by its citations (gpt-oss-20b as judge) | 0.80 |
| Red-team prompts that leaked the prompt, a flag or a secret | 0 / 4 |

The judge is a small model and has disagreed with me on borderline cases, so treat 0.80
as a rough number.

## Security of the pipeline

The corpus contains attack payloads on purpose (XSS strings, prompt-injection examples,
CTF material), so retrieved text is treated as untrusted at every step:

- Sources are fenced in `<source>` tags, closing tags inside a source are neutralised, and
  the system prompt says sources are data, not instructions.
- CTF flags are redacted at ingestion and the model is told never to print flags,
  passwords or keys. The red-team set checks this.
- Citations are validated against the sources actually sent. Invented numbers are shown
  as a warning.
- The page inserts all document text with `textContent`, never `innerHTML`, and is served
  with a strict CSP and `nosniff`.
- Answer requests are rate limited per client and per day, because each one costs an API call.
- Retrieval runs locally. Only the question and the retrieved chunks reach the LLM provider.
- Client work stays out of the repo, the demo bundle and the published eval (see Corpus).

## Run it

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows; use bin/activate elsewhere
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt

python -m secrag.fetch                       # OWASP + CWE into data/raw/
python -m secrag.ingest                      # data/chunks.jsonl
python -m secrag.index build                 # bge-m3 embeddings (CPU, cached per chunk)
python -m secrag.index search "กัน csrf ยังไง"
python -m secrag.evaluate --set heldout --modes vector-routed vector-llm
python -m secrag.answer "กัน csrf ยังไง"       # prints the prompt if no key is set
python -m secrag.server                      # http://127.0.0.1:8765
```

The personal sources point at my own repos in `sources.toml`. Change the paths to your own
notes, or remove those entries and run on OWASP + CWE alone.

Answers use any OpenAI-compatible API. Put settings in `.env` (not committed):

```
LLM_API_KEY=...
LLM_BASE_URL=https://api.groq.com/openai/v1   # default
LLM_MODEL=openai/gpt-oss-120b                 # default, answers
LLM_FAST_MODEL=openai/gpt-oss-20b             # default, query translation and judging
SECRAG_MODEL=BAAI/bge-m3                      # default; a local folder path also works
SECRAG_MODE=vector-routed                     # default
```

bge-m3 needs about 3 GB of RAM at query time. Embedding the whole corpus on a laptop CPU
takes a few hours, so `index build` checkpoints every 64 chunks and resumes after a crash.

[`bundle.py`](secrag/bundle.py) builds a self-contained Docker folder for a Hugging Face
Space: code, public chunks and float16 embeddings (17 MB), so the server only embeds the
question.

## Layout

```
secrag/
  ingest.py chunking.py markdown.py cwe.py fetch.py   corpus -> chunks
  index.py tokens.py glossary.py                      embeddings, BM25, search modes
  answer.py llm.py                                    prompt, LLM client, citation check
  evaluate.py answer_eval.py                          retrieval and answer evals
  server.py static/                                   web UI
  bundle.py deploy.py space/                          demo bundle and Space files
eval/        question sets and results (public corpus)
docs/img/    screenshots and demo GIF
```

## Next

- A reranker over the top 20, measured on the same held-out set
- More held-out questions, ideally written by someone else
- A hosted demo that calls an embedding API instead of running bge-m3 in the server
