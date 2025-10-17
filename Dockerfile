FROM python:3.11-slim

WORKDIR /app

# Install system depenencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ghostscript \
    libopencv-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python packages
RUN pip install "camelot-py[cv]"
RUN pip uninstall pypdf2 -y
RUN pip install pypdf2==2.12.1

# Copy requirements first for better caching
COPY app/requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ .

# giving root access to download the font
USER root
RUN mkdir -p /usr/local/lib/python3.11/site-packages/static && \
    chmod 777 /usr/local/lib/python3.11/site-packages/static

# Copy and setup SSL certificates while still root
COPY ssl/ /app/ssl/
RUN chmod 644 /app/ssl/cert.pem && chmod 644 /app/ssl/key.pem && chown -R root:root /app/ssl

# Create a non-root user to run the app
RUN useradd -m appuser
# Give necessary permissions
RUN mkdir -p /tmp/uploads && chown -R appuser:appuser /tmp/uploads
# Give appuser read access to SSL certificates
RUN chmod 644 /app/ssl/key.pem && chown -R appuser:appuser /app/ssl

# Switch to non-root user
USER appuser

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# RUN mkdir -p /tmp/model_download && \
#     marker_single /app/test.pdf --output_dir /tmp/model_download --output_format json || true && \
#     rm -rf /tmp/model_download

# Your existing CMD
CMD ["gunicorn", "--workers=2", "--timeout=1800", "--bind=0.0.0.0:5443", "--certfile=/app/ssl/cert.pem", "--keyfile=/app/ssl/key.pem", "main:app"]

# Expose port 5000
EXPOSE 5443
