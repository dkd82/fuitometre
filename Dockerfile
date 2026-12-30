FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sas ./sas
COPY fuitometre ./fuitometre
RUN useradd --no-create-home sas
USER sas
EXPOSE 8400
CMD ["uvicorn", "sas.passerelle:app", "--host", "0.0.0.0", "--port", "8400", "--no-access-log"]
