FROM python:3.12-alpine
WORKDIR /app
COPY app/server.py .
RUN adduser -D -H appuser
USER appuser
ENV PORT=5000
EXPOSE 5000
CMD ["python", "server.py"]
