#!/usr/bin/env bash
# Run once on the Ubuntu 24.04 VM:  bash deploy/docker/vm_setup.sh   (then log out/in, fill .env, docker compose up -d)
set -e
sudo apt-get update && sudo apt-get install -y docker.io docker-compose-v2 git
sudo apt-get install -y python3-pip
sudo usermod -aG docker "$USER"
sudo timedatectl set-timezone Asia/Kolkata
[ -f .env ] || cp deploy/windows/.env.example .env
echo "Now: nano .env  (fill values yourself), then: cd deploy/docker && docker compose up -d --build"
echo "Report: docker compose exec shadow python deploy/shadow/compare_report.py"
# download packages on the host (Docker-internal pip timed out on Azure)
mkdir -p wheels && python3 -m pip download -r requirements.txt -d wheels --only-binary=:all: --python-version 3.12 --implementation cp --abi cp312 --platform manylinux2014_x86_64 --platform manylinux_2_17_x86_64 --platform manylinux_2_28_x86_64 --platform any
