#!/bin/bash
set -euxo pipefail

exec > /var/log/alphaintel-bootstrap.log 2>&1

dnf update -y
dnf install -y docker git
systemctl enable docker
systemctl start docker

# Docker Compose v2 plugin
mkdir -p /usr/local/lib/docker/cli-plugins
curl -SL "https://github.com/docker/compose/releases/download/v2.29.7/docker-compose-linux-x86_64" \
  -o /usr/local/lib/docker/cli-plugins/docker-compose
chmod +x /usr/local/lib/docker/cli-plugins/docker-compose
ln -sf /usr/local/lib/docker/cli-plugins/docker-compose /usr/bin/docker-compose

APP_DIR="/opt/${project_name}"
mkdir -p "$APP_DIR"
cd "$APP_DIR"

if [ -n "${github_repo_url}" ]; then
  git clone "${github_repo_url}" repo || true
  if [ -d repo ]; then
    cp -a repo/. "$APP_DIR/"
    rm -rf repo
  fi
fi

cat > "$APP_DIR/.env" <<EOF
DATABASE_URL=${database_url}
QDRANT_URL=http://qdrant:6333
QDRANT_COLLECTION=company_documents
NEO4J_URI=bolt://neo4j:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=${neo4j_password}
GROQ_API_KEY=${groq_api_key}
GROQ_BASE_URL=https://api.groq.com/openai/v1
GROQ_LLM_MODEL=llama-3.3-70b-versatile
STORAGE_BACKEND=s3
S3_BUCKET=${s3_bucket}
S3_REGION=${aws_region}
S3_PREFIX=${s3_prefix}
RAW_DATA_DIR=/app/data/raw
REPORTS_DIR=/app/data/reports
CORS_ORIGINS=${cors_origins}
TELEGRAM_BOT_TOKEN=${telegram_bot_token}
TELEGRAM_API_BASE=http://api:8000
TELEGRAM_SSL_VERIFY=false
EOF

chmod 600 "$APP_DIR/.env"

if [ -f "$APP_DIR/docker-compose.aws.yml" ]; then
  docker compose -f docker-compose.yml -f docker-compose.aws.yml build
  docker compose -f docker-compose.yml -f docker-compose.aws.yml up -d
  sleep 30
  docker compose -f docker-compose.yml -f docker-compose.aws.yml exec -T api alembic upgrade head || true
fi

echo "Bootstrap complete. App URL: http://${public_ip}"
