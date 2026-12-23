# Start from a small Python image.
FROM python:3.12-slim
# Work inside /app in the box.
WORKDIR /app
# Install packages first, so Docker can reuse this step when only code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Copy the code in.
COPY . .
# Run as a normal user, not as root (the admin), so a break-in can do less.
RUN useradd --create-home trufati
USER trufati
# Start the server.
CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]