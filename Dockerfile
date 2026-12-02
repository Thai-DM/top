FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Ho_Chi_Minh \
    PLAYWRIGHT_BROWSERS_PATH=/home/user/.cache/ms-playwright

# Install ffmpeg, Vietnamese fonts (Noto + DejaVu), and Chromium system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    fontconfig \
    fonts-noto-core \
    fonts-dejavu-core \
    ca-certificates \
    curl \
    tzdata \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && playwright install-deps chromium

# Create non-root user (UID 1000) required by Hugging Face Spaces
RUN useradd -m -u 1000 -s /bin/bash user \
    && mkdir -p /app/data /app/data/jobs /tmp/sessions /home/user/.cache/ms-playwright \
    && chown -R 1000:1000 /app /tmp/sessions /home/user/.cache

COPY --chown=1000:1000 . .

USER user

# Install Playwright Chromium binary under UID 1000
RUN playwright install chromium

EXPOSE 7860

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]

