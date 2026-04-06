# Use official Python lightweight image
FROM python:3.10-slim

# Set the working directory inside the container
WORKDIR /app

# Copy requirements and install them
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy all your project files into the container
COPY . .

# Expose the port FastAPI runs on
EXPOSE 8000

# Command to run the app (adjust if your main.py is in a folder)
# Using 0.0.0.0 allows external traffic to reach it
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]