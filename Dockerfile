FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV STOCKFLOW_DB=/data/stockflow.db
EXPOSE 5050
CMD ["flask","--app","app","run","--host=0.0.0.0","--port=5050"]
