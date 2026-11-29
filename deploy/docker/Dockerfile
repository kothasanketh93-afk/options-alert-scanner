FROM python:3.12-slim
ENV TZ=Asia/Kolkata PYTHONUNBUFFERED=1 SHADOW_HOME=/data
RUN apt-get update && apt-get install -y --no-install-recommends git tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
# Packages are downloaded on the VM host first (deploy/docker/vm_setup.sh -> wheels/), so the build needs no internet from inside Docker
# (Azure India: pip inside containers timed out reading pypi.org while the host itself was fine).
COPY wheels /wheels
RUN pip install --no-cache-dir --no-index --find-links /wheels -r requirements.txt
COPY . .
CMD ["python", "deploy/docker/scheduler.py"]
