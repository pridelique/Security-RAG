FROM python:3.12-slim

# Hugging Face Spaces run the container as uid 1000
RUN useradd -m -u 1000 app
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt

ENV HF_HOME=/app/.cache/huggingface \
    SECRAG_MODEL={{HUB_MODEL}} \
    SECRAG_MODE={{MODE}} \
    SECRAG_DATA=/app/data \
    SECRAG_FRAME_ANCESTORS=https://huggingface.co \
    PYTHONUNBUFFERED=1

# Download the embedding model at build time, so the running app never calls the Hub.
RUN python -c "from sentence_transformers import SentenceTransformer as S; S('{{HUB_MODEL}}', device='cpu')" \
 && chown -R app /app/.cache

COPY --chown=app . .
USER app
EXPOSE 7860
CMD ["python", "-m", "secrag.server", "--host", "0.0.0.0", "--port", "7860"]
