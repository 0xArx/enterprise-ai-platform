FROM python:3.13-alpine AS wheels
COPY requirements.txt /app/
RUN pip wheel --no-cache-dir --only-binary=:all: -r /app/requirements.txt -w /wheels
FROM python:3.13-alpine
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN --mount=type=bind,from=wheels,source=/wheels,target=/wheels pip install --no-index --no-cache-dir --no-deps /wheels/*.whl
RUN apk upgrade --no-cache && python -m pip uninstall -y pip
COPY src/ src/
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=4s CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://localhost:8080/livez',timeout=3)"]
CMD ["python","-m","uvicorn","src.app:app","--host","0.0.0.0","--port","8080","--no-access-log"]
