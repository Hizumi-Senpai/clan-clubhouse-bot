FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY scroll scroll
ENV DATABASE=/data/scroll.db PYTHONUNBUFFERED=1
EXPOSE 8080
VOLUME /data
USER 99:100
CMD ["python", "-m", "scroll.bot"]
