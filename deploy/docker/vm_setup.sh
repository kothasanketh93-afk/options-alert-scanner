#!/usr/bin/env bash
# Run once on the Ubuntu 24.04 VM:  bash deploy/docker/vm_setup.sh   (then log out/in, fill .env, docker compose up -d)
set -e
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git
sudo usermod -aG docker "$USER"
sudo timedatectl set-timezone Asia/Kolkata
[ -f .env ] || cp deploy/windows/.env.example .env
echo "Now: nano .env  (fill values yourself), then: cd deploy/docker && docker compose up -d --build"
echo "Report: docker compose exec shadow python deploy/shadow/compare_report.py"
