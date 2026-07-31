FROM python:3.10-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /workspace

# Install system dependencies (including OpenCV dependencies for PaddleOCR)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    ffmpeg \
    libsm6 \
    libxext6 \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy and install python package dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# CPU-only deep learning models pre-download (uncomment to load real models)
# RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
# RUN pip install --no-cache-dir paddlepaddle paddleocr "transformers<5" surya-ocr

# Copy project code
COPY app /workspace/app

EXPOSE 8000

# Default command to run FastAPI web app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
