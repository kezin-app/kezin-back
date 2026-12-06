#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this script as root." >&2
  exit 1
fi

project_name="${PROJECT_NAME:-kezin-back}"
environment="${ENVIRONMENT_NAME:-development}"
script_directory="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source_directory="$(cd "${script_directory}/../.." && pwd)"
app_directory="/opt/${project_name}-${environment}"
env_file="${app_directory}/.env"
example_file="${source_directory}/config/run/config.example.env"

[[ "${project_name}" =~ ^[a-z0-9][a-z0-9-]*$ ]] || {
  echo "PROJECT_NAME may contain only lowercase letters, digits, and hyphens." >&2
  exit 1
}
[[ "${environment}" == "development" ]] || {
  echo "This VM deployment supports only the development environment." >&2
  exit 1
}

install_docker() {
  if command -v apt-get >/dev/null 2>&1; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io curl openssl cron
    DEBIAN_FRONTEND=noninteractive apt-get install -y docker-compose-v2 || true
    systemctl enable --now cron
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y docker openssl cronie
    command -v curl >/dev/null 2>&1 || dnf install -y curl-minimal
    systemctl enable --now crond
  else
    echo "Only Ubuntu/Debian and RHEL-family hosts are supported." >&2
    exit 1
  fi
  systemctl enable --now docker
}

install_compose_plugin() {
  if docker compose version >/dev/null 2>&1; then
    return
  fi
  local architecture
  case "$(uname -m)" in
    x86_64 | amd64) architecture="x86_64" ;;
    aarch64 | arm64) architecture="aarch64" ;;
    *)
      echo "Unsupported CPU architecture: $(uname -m)" >&2
      exit 1
      ;;
  esac
  install -d -m 0755 /usr/local/lib/docker/cli-plugins
  curl --fail --silent --show-error --location --retry 3 \
    "https://github.com/docker/compose/releases/latest/download/docker-compose-linux-${architecture}" \
    --output /usr/local/lib/docker/cli-plugins/docker-compose
  chmod 0755 /usr/local/lib/docker/cli-plugins/docker-compose
  docker compose version
}

upsert_env() {
  local key="$1"
  local value="$2"
  local temporary_file
  temporary_file="$(mktemp)"
  grep -v "^${key}=" "${env_file}" >"${temporary_file}" || true
  printf '%s=%s\n' "${key}" "${value}" >>"${temporary_file}"
  cat "${temporary_file}" >"${env_file}"
  rm -f "${temporary_file}"
}

env_has_key() {
  grep -q "^$1=" "${env_file}"
}

random_hex() {
  openssl rand -hex "$1"
}

create_env_file() {
  install -m 0600 "${example_file}" "${env_file}"
  upsert_env "ENVIRONMENT" "development"
  upsert_env "POSTGRES_USER" "kezin"
  upsert_env "POSTGRES_PASSWORD" "$(random_hex 24)"
  upsert_env "POSTGRES_DB" "kezin"
  upsert_env "POSTGRES_PORT" "5432"
  upsert_env "REDIS_PORT" "6379"
  upsert_env "JWT_SECRET_KEY" "$(random_hex 32)"
  upsert_env "AUTH_OTP_HMAC_KEY" "$(random_hex 32)"
  upsert_env "AUTH_IDENTIFIER_HMAC_KEY" "$(random_hex 32)"
  upsert_env "PRIVATE_LINK_HMAC_KEY" "$(random_hex 32)"
  upsert_env "ATTENDANCE_QR_SECRET" "$(random_hex 32)"
  upsert_env "AWS_ACCESS_KEY_ID" "kezin$(random_hex 8)"
  upsert_env "AWS_SECRET_ACCESS_KEY" "$(random_hex 24)"
  upsert_env "DEV_OTP_CODE" "$(printf '%06d' "$((10#$(od -An -N4 -tu4 /dev/urandom | tr -d ' ') % 1000000))")"
  upsert_env "DOMAIN_NAME" "_"
  upsert_env "S3_DOMAIN_NAME" "s3.invalid"
  upsert_env "ADMIN_DOMAIN_NAME" "admin.invalid"
  upsert_env "NGINX_SSL_CERTIFICATE" "/etc/nginx/self-signed/fullchain.pem"
  upsert_env "NGINX_SSL_CERTIFICATE_KEY" "/etc/nginx/self-signed/privkey.pem"
  upsert_env "S3_PUBLIC_ENDPOINT_URL" "http://127.0.0.1:8333"
  echo "Created ${env_file}. Share DEV_OTP_CODE with the team: grep DEV_OTP_CODE ${env_file}"
}

merge_new_example_keys() {
  local line key
  while IFS= read -r line; do
    [[ "${line}" =~ ^([A-Z][A-Z0-9_]*)=(.*)$ ]] || continue
    key="${BASH_REMATCH[1]}"
    env_has_key "${key}" || upsert_env "${key}" "${BASH_REMATCH[2]}"
  done <"${example_file}"
}

if ! command -v docker >/dev/null 2>&1; then
  install_docker
else
  systemctl enable --now docker
fi
install_compose_plugin

install -d -m 0750 "${app_directory}/nginx"
install -d -m 0755 "${app_directory}/admin/releases/placeholder"
if [[ ! -e "${app_directory}/admin/current" ]]; then
  printf '<!doctype html><title>Kezin admin</title><p>The admin has not been deployed yet.</p>\n' \
    >"${app_directory}/admin/releases/placeholder/index.html"
  ln -sfn releases/placeholder "${app_directory}/admin/current"
fi

install -m 0644 "${script_directory}/docker-compose.yml" "${app_directory}/docker-compose.yml"
install -m 0644 "${script_directory}/nginx/default.conf.template" "${app_directory}/nginx/default.conf.template"

if [[ -f "${env_file}" ]]; then
  merge_new_example_keys
else
  create_env_file
fi

if [[ -n "${CORS_ALLOWED_ORIGINS:-}" ]]; then
  upsert_env "CORS_ALLOWED_ORIGINS" "${CORS_ALLOWED_ORIGINS}"
fi
if [[ -n "${CORS_ALLOW_CREDENTIALS:-}" ]]; then
  upsert_env "CORS_ALLOW_CREDENTIALS" "${CORS_ALLOW_CREDENTIALS}"
fi
if [[ -n "${ADMIN_APP_BASE_URL:-}" ]]; then
  upsert_env "ADMIN_APP_BASE_URL" "${ADMIN_APP_BASE_URL}"
fi
chmod 0600 "${env_file}"
