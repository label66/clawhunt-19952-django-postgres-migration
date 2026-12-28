FROM python:3.12-slim
WORKDIR /app
COPY workspace/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY workspace/ /app/workspace/
COPY solution/ /app/solution/
COPY verifier/ /app/verifier/
WORKDIR /app/workspace
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate billing 0001 && python manage.py seed_legacy && python manage.py runserver 0.0.0.0:8000"]
