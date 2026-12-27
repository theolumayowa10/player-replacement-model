FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY scout scout
COPY web web
COPY reports reports
RUN python -m scout build
EXPOSE 8000
CMD ["uvicorn", "scout.api:app", "--host", "0.0.0.0", "--port", "8000"]
