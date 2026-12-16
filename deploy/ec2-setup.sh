#!/usr/bin/env bash
# Blissful Abodes - Ubuntu 24.04 EC2 Production Bootstrap Script
set -euo pipefail

APP_DIR="/var/www/blissful-abodes"

echo "=== 1. Installing system dependencies ==="
sudo apt-get update
sudo apt-get install -y python3-venv python3-pip nginx

echo "=== 2. Creating virtual environment and installing requirements ==="
cd "$APP_DIR"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

echo "=== 3. Checking .env ==="
if [ ! -f "$APP_DIR/.env" ]; then
    SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
    cp "$APP_DIR/.env.example" "$APP_DIR/.env"
    sed -i "s/^FLASK_ENV=.*/FLASK_ENV=production/" "$APP_DIR/.env"
    sed -i "s/^FLASK_DEBUG=.*/FLASK_DEBUG=False/" "$APP_DIR/.env"
    sed -i "s/^SECRET_KEY=.*/SECRET_KEY=${SECRET_KEY}/" "$APP_DIR/.env"
    sed -i "s/^AWS_DEFAULT_REGION=.*/AWS_DEFAULT_REGION=ap-southeast-2/" "$APP_DIR/.env"
    sed -i "s/^AWS_REGION=.*/AWS_REGION=ap-southeast-2/" "$APP_DIR/.env"
    sed -i "s/^DYNAMODB_TABLE_NAME=.*/DYNAMODB_TABLE_NAME=Hotels/" "$APP_DIR/.env"
    sed -i "/^DYNAMODB_USERS_TABLE=/d" "$APP_DIR/.env"
    sed -i "/^DYNAMODB_ROOMS_TABLE=/d" "$APP_DIR/.env"
    sed -i "/^DYNAMODB_BOOKINGS_TABLE=/d" "$APP_DIR/.env"
    sed -i "s/^SNS_ENABLED=.*/SNS_ENABLED=False/" "$APP_DIR/.env"
    echo "Created $APP_DIR/.env — set SNS_TOPIC_ARN and SNS_ENABLED=True once SNS is ready!"
fi

sudo chown -R ubuntu:www-data "$APP_DIR"
sudo chmod 600 "$APP_DIR/.env"
sudo chmod -R a+rX "$APP_DIR/static"

echo "=== 4. Installing systemd service and Nginx config ==="
sudo cp "$APP_DIR/deploy/blissful-abodes.service" /etc/systemd/system/blissful-abodes.service
sudo systemctl daemon-reload
sudo systemctl enable blissful-abodes
sudo systemctl restart blissful-abodes

sudo cp "$APP_DIR/deploy/nginx-blissful-abodes.conf" /etc/nginx/sites-available/blissful-abodes
sudo ln -sf /etc/nginx/sites-available/blissful-abodes /etc/nginx/sites-enabled/blissful-abodes
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl restart nginx

echo "=== Deployment configured! Check: http://$(curl -s http://169.254.169.254/latest/meta-data/public-ipv4 || echo 'localhost')/health?check=aws ==="
