---
title: sec-rag
emoji: 🔐
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

# sec-rag demo

Search over web security notes, CTF writeups, security assessment reports, the OWASP
Cheat Sheet Series and MITRE CWE, in Thai or English. Embeddings: `{{HUB_MODEL}}`,
default mode `{{MODE}}`.

Source code, the retrieval eval and the ablation results:
see the project repository.

Cited answers need an `LLM_API_KEY` Space secret (any OpenAI-compatible API, Groq by
default; `LLM_BASE_URL` and `LLM_MODEL` are optional). Without it the demo is search-only.

Content credits: OWASP Cheat Sheet Series (CC BY-SA 4.0); MITRE CWE (CWE Terms of Use).
