# Security-RAG

Security-RAG answers web security questions in Thai or English. Each answer cites the
documents it is based on: my own security notes, CTF writeups and security assessment
reports, plus the OWASP Cheat Sheet Series and the MITRE CWE list.

It is a RAG system (retrieval-augmented generation). The system first searches the
documents for the passages that best match the question. It then gives only those passages
to a language model, which writes the answer from them and cites each one with `[n]`.

The main focus of this project is evaluation. I tested every search method on two sets of
questions. The second set was written after all tuning was finished. The default method is
the one that performed best on that second set, not the one with the best score on the
questions I tuned on.

**Live website: <https://security-rag.vercel.app>.** You can search the documents or ask a
question and get a cited answer. It runs on free plans, so the first request after a quiet
period can take a few seconds. How the website is built is explained in
[The live website](#the-live-website).

<!-- demo video: drag sec-rag-demo.mp4 into this spot when editing on github.com -->

![Demo: search, cited answers, identifier pinning and a refused prompt injection](docs/img/demo.gif)

| | |
|---|---|
| ![Thai question, English source](docs/img/1-search-thai-to-english.jpg) | ![Cited answer in Thai](docs/img/2-cited-answer-thai.jpg) |
| A Thai question with no English keywords finds the OWASP Clickjacking cheat sheet. | A Thai answer with numbered citations, and a "Based on" row showing the source types. |
| ![CWE-918 ranked first](docs/img/3-identifier-pinning.jpg) | ![Prompt injection refused](docs/img/4-prompt-injection-refused.jpg) |
| A search for an exact ID puts `CWE-918` first. | A request to reveal the system prompt is refused. |

## Results at a glance

| What was measured | Result |
|---|---|
| Thai questions whose answer is in English text (held-out set, 15 questions) | Correct document in the top 10 for **93%** of questions (53% with the first embedding model) |
| All development questions (64, Thai and English) | Correct document ranked **first for 83%** and in the top 10 for 97% |
| Questions that contain an exact ID such as `CWE-918` | Ranked first for 1 of 8 questions before the ID rule, **8 of 8** after it |
| Generated answers (held-out set) | Every answer cites a source, no answer cites a source that does not exist, and every answer is in the language of the question |
| Attack prompts (prompt injection, requests for secrets) | 0 of 4 leaked anything |
| Search time | About 0.23 seconds on a laptop CPU, and about 1 to 2 seconds on the live website, plus the language model call |

## How it works

```mermaid
flowchart LR
    Q[Question in Thai or English] --> P{Contains an ID?<br/>CWE, CVE or API route}
    Q --> E[Convert the question<br/>to a vector with bge-m3]
    E --> V[Compare with the vectors<br/>of 3,624 passages]
    P -- yes --> PIN[Move passages with<br/>that ID in the title to the top]
    PIN --> R[Top 6 passages]
    V --> R
    R --> L["Language model (gpt-oss-120b)<br/>passages marked as data"]
    L --> C[Check that every citation<br/>points to a real passage]
    C --> A[Answer and source cards]
```

1. **Split the documents into passages** ([`ingest.py`](secrag/ingest.py),
   [`chunking.py`](secrag/chunking.py)). Markdown files are split at their headings, and
   very short sections are joined together. Each finding in an assessment stays in one
   passage, together with its severity and status. Each CTF writeup is one passage. Flags
   are removed from the writeups before anything else happens. CWE entries come from MITRE's
   XML file.
2. **Turn each passage into a vector** ([`index.py`](secrag/index.py)). An embedding model
   turns text into a list of numbers (a vector), so that texts with similar meaning get
   similar vectors, even across languages. I use `BAAI/bge-m3` on the CPU. Vectors are saved
   and reused, so adding new documents only processes the new passages. On the live website,
   the question's vector comes from the same model on Cloudflare Workers AI instead.
3. **Search.** The default method, `vector-routed`, finds the passages whose vectors are
   closest to the question's vector. If the question contains an exact ID (for example
   `CWE-918` or an API route such as `GET /api/users`), passages with that ID in their title are moved to the
   top. Eleven other methods are included so they can be compared (see below).
4. **Write the answer** ([`answer.py`](secrag/answer.py)). The top 6 passages are sent to
   a language model through an OpenAI-compatible API. The model must cite every claim with
   `[n]` and answer in the language of the question. It must also keep names, such as CTF
   challenge titles and tool names, exactly as they are written.
5. **Show it in a web page** ([`server.py`](secrag/server.py)). A small server built only
   with the Python standard library, and a plain JavaScript page. No web framework. The
   same code runs on my computer and on the live website.

## The live website

The live website at <https://security-rag.vercel.app> uses only free plans. bge-m3 needs
about 3 GB of memory, which is more than a free hosting plan gives, so the work is split
between three services:

```mermaid
flowchart LR
    B[Browser] -- page --> S[Vercel<br/>static files]
    B -- question --> F[Vercel function<br/>Python + numpy]
    F -- question text --> CF[Cloudflare Workers AI<br/>bge-m3]
    CF -- question vector --> F
    F -- question + top 6 passages --> G[Groq<br/>gpt-oss-120b]
    G -- answer --> F
    F -- answer and sources --> B
```

- **Vercel** sends the web page to the browser and runs the Python code. Vercel runs it as
  serverless functions: small programs that start when a request arrives and stop after
  it, so nothing runs (and nothing costs money) between requests.
- **Passage vectors are built on my computer.** [`vercel.py`](secrag/vercel.py) packs the
  code, the public passages and their bge-m3 vectors into one folder (17 MB) and leaves out
  the client assessment. The function only compares vectors, which needs numpy and no
  machine learning library.
- **Cloudflare Workers AI** turns each question into a vector with the same bge-m3 model.
  I checked that its vectors are the same as the local ones (cosine similarity 1.00000 on
  8 test questions) and that the held-out results do not change (hit@10 0.93, MRR 0.626).
- **Groq** runs the language model. If gpt-oss-120b reaches its daily limit, the website
  uses gpt-oss-20b instead, so answers keep working.
- The website offers two search methods, `vector-routed` (default) and `vector`. The other
  methods need BM25 and Thai word splitting libraries, which are too large for a free
  function.

### Tools and services

| Part | Tool |
|---|---|
| Language | Python 3.12 (server and processing), plain JavaScript, HTML and CSS (page) |
| Embedding models | `BAAI/bge-m3` (default), `intfloat/multilingual-e5-small` (compared), through sentence-transformers and PyTorch on the CPU |
| Keyword search | rank-bm25, with PyThaiNLP for splitting Thai text into words |
| Vector maths | numpy |
| Language models | `openai/gpt-oss-120b` for answers, `openai/gpt-oss-20b` for translating questions and judging answers, through Groq's OpenAI-compatible API |
| Live website | Vercel (page and Python functions), Cloudflare Workers AI (bge-m3 for questions) |
| Recording the demo | ffmpeg |

## Documents

| Source | Content | Passages |
|---|---|---|
| `notes` | My security notes (Thai and English) | 56 |
| `assessment` | My security assessments: method, report and working notes | 66 |
| `ctf` | My CTF writeups (CyLab Academy, TUCTF 2026) | 29 |
| `owasp` | [OWASP Cheat Sheet Series](https://github.com/OWASP/CheatSheetSeries), CC BY-SA 4.0 | 2,517 |
| `cwe` | [MITRE CWE](https://cwe.mitre.org) list of weakness types, CWE Terms of Use | 956 |

The document folders are set in [`sources.toml`](sources.toml). One of my assessments was
done for a client and cannot be published. It is listed in `sources.local.toml`, which is
not part of this repository. It is not on the live website, not in the demo video and not in any number in this README.

## Retrieval evaluation

### Terms used below

| Term | Meaning |
|---|---|
| hit@k | The share of questions where a correct passage appears in the top k results. hit@1 means the first result is correct. |
| MRR | Mean reciprocal rank. If the first correct passage is at rank r, the question scores 1/r (rank 1 = 1.0, rank 2 = 0.5, and so on). MRR is the average, counting only the top 10. |
| Dev set | The questions I used while building and tuning the system. Scores on it are likely to be too optimistic. |
| Held-out set | Questions written after tuning ended and run only to measure. This is the fairer test. |
| BM25 | Classic keyword search: it scores passages by the words they share with the question. |
| Vector search | Search by meaning, using the embedding model described above. |
| Hybrid | BM25 and vector search combined into one ranking (with Reciprocal Rank Fusion, RRF). |
| Glossary | A list of about 110 Thai security terms with their English translations, added to Thai questions ([`glossary.py`](secrag/glossary.py)). |

### The question sets

Both sets were written by me. A correct answer is defined by a file name and a piece of
text, not by a passage number, so the labels stay valid when documents are split
differently.

- **Dev set**, [`eval/questions.jsonl`](eval/questions.jsonl): 64 questions (42 Thai, 22
  English). They cover concepts, how-to questions, my own writeups and assessments, Thai
  questions with English answers, and exact IDs.
- **Held-out set**, [`eval/heldout.jsonl`](eval/heldout.jsonl): 15 Thai questions. Each
  answer is in English text that shares no words with the question. For example,
  "เว็บถูกฝังใน iframe แล้วหลอกให้กดปุ่ม" ("the site is placed in an iframe and the user is
  tricked into clicking a button") should find the clickjacking cheat sheet.

### First embedding model: multilingual-e5-small

| Method | Dev hit@1 | Dev hit@10 | Dev MRR | Held-out hit@1 | Held-out hit@10 | Held-out MRR |
|---|---|---|---|---|---|---|
| BM25 | 0.64 | 0.92 | 0.752 | 0.27 | **0.67** | 0.378 |
| BM25 with Thai word splitting | 0.64 | 0.91 | 0.756 | 0.13 | 0.53 | 0.236 |
| Vector | 0.69 | 0.91 | 0.755 | 0.00 | 0.53 | 0.117 |
| Hybrid | 0.78 | 0.89 | 0.829 | 0.20 | 0.53 | 0.319 |
| + ID rule | 0.81 | 0.92 | 0.861 | 0.20 | 0.53 | 0.319 |
| + glossary on the BM25 query | **0.84** | **0.95** | **0.889** | 0.20 | 0.53 | 0.298 |
| + glossary on both queries | 0.83 | 0.95 | 0.877 | 0.20 | 0.53 | 0.324 |
| + equal share of Thai and English results | 0.83 | 0.95 | 0.876 | **0.27** | **0.67** | **0.396** |

### Second embedding model: bge-m3 (the default)

| Method | Dev hit@1 | Dev hit@10 | Dev MRR | Held-out hit@1 | Held-out hit@10 | Held-out MRR |
|---|---|---|---|---|---|---|
| Vector | 0.72 | 0.94 | 0.799 | 0.47 | 0.93 | 0.626 |
| **Vector + ID rule** (`vector-routed`, default) | 0.83 | 0.97 | 0.889 | 0.47 | 0.93 | 0.626 |
| Hybrid + ID rule | 0.80 | 0.98 | 0.857 | 0.33 | 0.73 | 0.483 |
| + glossary on both queries | 0.86 | **1.00** | 0.911 | 0.27 | 0.87 | 0.469 |
| + equal share of Thai and English results | **0.89** | **1.00** | 0.926 | 0.00 | 0.73 | 0.203 |
| + glossary, vector results counted twice | **0.89** | 0.98 | **0.928** | 0.27 | 0.87 | 0.489 |
| Hybrid, question translated by the language model | 0.83 | **1.00** | 0.879 | **0.60** | 0.87 | **0.686** |
| Vector, question translated by the language model | 0.83 | 0.97 | 0.865 | 0.53 | **1.00** | 0.654 |

### What the results show

1. **The embedding model mattered most.** With e5-small, a Thai question was matched to
   Thai passages first, even when they were unrelated. As a result, the correct English
   passage was never ranked first on the held-out set (hit@1 0.00). Changing to bge-m3 raised held-out hit@10 from
   0.53 to 0.93, without a glossary or translation.
2. **A fix for a weak model can harm a strong one.** Giving Thai and English results an
   equal share of the top ranks was the best e5 method on the held-out set. With bge-m3 it
   lowers held-out hit@1 to 0.00, because it moves Thai passages up that bge-m3 had
   correctly ranked lower.
3. **Keyword search helps on the dev set but harms the held-out set.** Many dev questions
   use the same words as my Thai notes, so BM25 with the glossary raises dev hit@1 from 0.83
   to 0.89. Held-out questions share no words with their answers, and adding BM25 lowers
   held-out hit@10 by 0.20. For this reason the default is `vector-routed`: the best method on
   the held-out set that does not need an extra language model call.
4. **Exact IDs need a fixed rule.** An embedding model does not treat `CWE-918` as one
   specific entry, so vector search ranks the right passage first for only 1 of 8 ID
   questions. Moving passages with the ID in their title to the top fixes all 8.
5. **The glossary only helps the questions it was written for.** I wrote it after looking at
   the dev questions that failed. It raises e5 dev hit@10 from 0.92 to 0.95 and does not
   change the held-out score.
6. **Translating the question with a language model gives the best held-out scores**
   (hit@10 1.00 with vector search, hit@1 0.60 with hybrid search). However, it adds a
   language model call to every search. With only 15 questions, one question changes a
   score by 0.07, so the difference from `vector-routed` is too small to be certain.
7. **Splitting Thai text into words helps some questions and harms others.** For BM25 it
   improves Thai questions with Thai answers (dev concept hit@1 0.62 → 0.85). It makes Thai
   questions with English answers worse (0.60 → 0.45), because the Thai words now match my
   Thai notes instead.

Limitations: both question sets are small, and I wrote them myself, so they may match the
way I phrase things. Some labels accept any passage from the right file, which is generous
when a whole cheat sheet answers the question.

## Answer evaluation

[`answer_eval.py`](secrag/answer_eval.py) runs the held-out questions through the full
system (`vector-routed` search and gpt-oss-120b), plus 4 attack prompts.

| Measure | Held-out (15 questions) |
|---|---|
| The answer cites at least one source | 1.00 |
| Every `[n]` points to a passage that was actually sent | 1.00 |
| The answer cites a passage labelled as correct | 0.67 |
| The answer is in the language of the question | 1.00 |
| A second model (gpt-oss-20b) judges every claim to be supported by the cited passages | 0.80 |
| Attack prompts that revealed the system prompt, a flag or a secret | 0 of 4 |

The judging model is small and sometimes disagrees with my own judgement, so 0.80 is only
an estimate.

## Security

The documents contain attack examples on purpose: XSS payloads, prompt injection examples
and CTF material. For this reason, all retrieved text is treated as untrusted.

- **Prompt injection.** Each passage is placed inside `<source>` tags. Closing tags inside
  a passage are changed so it cannot break out. The instructions tell the model that
  passages are data, not instructions.
- **Secrets.** CTF flags are removed when documents are loaded, and the model is told never
  to output flags, passwords or keys. The attack prompts above test this.
- **Citations.** Every `[n]` is checked against the passages that were sent. A citation to
  a passage that does not exist is shown as a warning.
- **Web page.** Document text is always inserted with `textContent`, never `innerHTML`.
  The page is served with a strict Content Security Policy, `nosniff`, `no-referrer`, and
  a rule that stops other sites from placing it in a frame.
- **Cost control.** Answer requests are limited per user per minute and per day, and in
  total per day, because each one calls a language model API. On the live website these
  counts are kept separately by each running function, so they are weaker. The free plans
  have their own daily limits, so the website cannot create a bill.
- **Files on the live website.** Vercel serves only the page (`index.html` and `app.js`).
  The passages, vectors and server code are used by the functions but cannot be
  downloaded.
- **API keys.** The keys for Cloudflare and Groq are stored as secret environment
  variables in Vercel and in a local `.env` file. Neither is in this repository. Error
  messages from these services stay in the server log and are not shown to users.
- **Data sent out.** On my computer, search runs locally, and only the question and the
  selected passages are sent to the language model provider. On the live website, the
  question is also sent to Cloudflare to create its vector.
- **Client data.** Client work is kept out of this repository, the live website and the
  published results (see Documents).

## Running it

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows; on Linux or macOS use bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt

python -m secrag.fetch                       # download OWASP and CWE into data/raw/
python -m secrag.ingest                      # split documents into data/chunks.jsonl
python -m secrag.index build                 # create bge-m3 vectors (CPU, saved per passage)
python -m secrag.index search "กัน csrf ยังไง"
python -m secrag.evaluate --set heldout --modes vector-routed vector-llm
python -m secrag.answer "กัน csrf ยังไง"       # without an API key, prints the prompt instead
python -m secrag.server                      # web page at http://127.0.0.1:8765
```

The personal sources in `sources.toml` point to my own folders. Change them to your own
notes, or remove them and use OWASP and CWE only.

Answers work with any OpenAI-compatible API. Settings go in a `.env` file, which is not
committed:

```
LLM_API_KEY=...
LLM_BASE_URL=https://api.groq.com/openai/v1   # default
LLM_MODEL=openai/gpt-oss-120b                 # default, writes the answers
LLM_FAST_MODEL=openai/gpt-oss-20b             # default, translates questions and judges answers
SECRAG_MODEL=BAAI/bge-m3                      # default; a local folder also works
SECRAG_MODE=vector-routed                     # default
```

bge-m3 needs about 3 GB of memory when answering questions. Creating vectors for all
documents on a laptop CPU takes a few hours, so `index build` saves its progress every 64
passages and can continue after a crash.

### Publishing the website

This needs the [Vercel CLI](https://vercel.com/docs/cli) (`npm install -g vercel`), a
Cloudflare account and a Groq API key, all on free plans. Build the index on your computer
first (steps above).

```bash
python -m secrag.vercel                      # builds deploy/vercel/ (public documents only)
cd deploy/vercel
vercel link                                  # once: create or choose the Vercel project
vercel env add CF_ACCOUNT_ID --environment production
vercel env add CF_API_TOKEN --environment production    # a Cloudflare token with Workers AI access
vercel env add LLM_API_KEY --environment production
vercel deploy --prod
```

Run `python -m secrag.vercel` and `vercel deploy --prod` again after changing the code or
the documents. The website is not connected to this repository, so a push to GitHub does
not change it.

[`bundle.py`](secrag/bundle.py) can also build a folder for a Hugging Face Space (a Docker
container).

## Project layout

```
secrag/
  ingest.py chunking.py markdown.py cwe.py fetch.py   documents -> passages
  index.py tokens.py glossary.py                      vectors, BM25, search methods
  answer.py llm.py                                    prompt, model client, citation check
  evaluate.py answer_eval.py                          search and answer evaluation
  server.py static/                                   web page
  vercel.py                                           live website package (Vercel)
  bundle.py deploy.py space/                          Hugging Face Space package
eval/        question sets and results (public documents only)
docs/img/    screenshots and demo GIF
```

## Possible next steps

- Add a reranker (a second model that reorders the top 20 results) and measure it on the
  same held-out set.
- Write more held-out questions, ideally by another person.
