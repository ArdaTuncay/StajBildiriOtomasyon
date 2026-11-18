#!/usr/bin/env bash
# Oracle Cloud (Ubuntu 22.04/24.04) sunucusunu StajBot için hazırlar. Bir kez çalıştırılır:
#   bash deploy/oracle-setup.sh
# Yaptıkları: swap (1 GB RAM'li makinelerde gerekli), Docker + compose kurulumu,
# kullanıcıyı docker grubuna ekleme, saat dilimini Europe/Istanbul yapma.
set -euo pipefail

if [[ $EUID -eq 0 ]]; then
  echo "Bu betiği root olarak değil, normal kullanıcıyla (ubuntu) çalıştır; gerektiğinde sudo ister."
  exit 1
fi

echo "==> Saat dilimi"
sudo timedatectl set-timezone Europe/Istanbul || true

echo "==> Swap"
mem_mb=$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)
if [[ $(swapon --show | wc -l) -eq 0 && $mem_mb -lt 4096 ]]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  echo "    2 GB swap eklendi (RAM: ${mem_mb} MB)"
else
  echo "    gerek yok (RAM: ${mem_mb} MB, swap: $(swapon --show --noheadings | wc -l) alan)"
fi

echo "==> Docker"
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl git
  curl -fsSL https://get.docker.com | sudo sh
else
  echo "    zaten kurulu: $(docker --version)"
fi
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"

echo "==> Otomatik güvenlik güncellemeleri"
sudo apt-get install -y unattended-upgrades >/dev/null
sudo dpkg-reconfigure -f noninteractive unattended-upgrades || true

cat <<'MSG'

Kurulum tamam. Docker grubunun etkinleşmesi için oturumu kapatıp yeniden bağlan:
    exit   →   ssh ubuntu@<sunucu-ip>

Sonra proje klasöründe:
    cp .env.example .env && nano .env      # TELEGRAM_BOT_TOKEN (ve ADMIN_CHAT_ID) yaz
    docker compose up -d --build
    docker compose logs -f
MSG
