FROM python:3.13-slim-bookworm

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends poppler-utils tesseract-ocr tesseract-ocr-spa \
    && rm -rf /var/lib/apt/lists/*
COPY sistema/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sistema/ sistema/
COPY dist/styles.css sistema/static/demo.css
COPY src/logo-justicia-justa.png sistema/static/logo-justicia-justa.png

USER 10001:10001
EXPOSE 8080
CMD ["waitress-serve", "--listen=0.0.0.0:8080", "--max-request-body-size=69206016", "--call", "sistema:create_app"]
