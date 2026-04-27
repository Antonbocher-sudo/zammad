FROM python:3.12-slim

WORKDIR /app
COPY . .

RUN python -m unittest discover -s tests

EXPOSE 8080
ENV PORT=8080

CMD ["python", "app.py"]
