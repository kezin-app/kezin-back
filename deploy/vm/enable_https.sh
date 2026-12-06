#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this script as root." >&2
  exit 1
fi

usage="Usage: enable_https.sh <api-domain> <s3-domain> <email> [admin-domain]"
api_domain="${1:?${usage}}"
s3_domain="${2:?${usage}}"
email="${3:?${usage}}"
admin_domain="${4:-}"
project_name="${PROJECT_NAME:-kezin-back}"
app_directory="/opt/${project_name}-development"
env_file="${app_directory}/.env"

[[ "${api_domain}" =~ ^[A-Za-z0-9.-]+$ && "${s3_domain}" =~ ^[A-Za-z0-9.-]+$ ]] || {
  echo "Domain contains unsupported characters." >&2
  exit 1
}
[[ -z "${admin_domain}" || "${admin_domain}" =~ ^[A-Za-z0-9.-]+$ ]] || {
  echo "Admin domain contains unsupported characters." >&2
  exit 1
}
[[ "${email}" =~ ^[^[:space:]@]+@[^[:space:]@]+$ ]] || {
  echo "Email is invalid." >&2
  exit 1
}
[[ -f "${env_file}" ]] || {
  echo "Missing ${env_file}. Deploy the application first." >&2
  exit 1
}

upsert_env() {
  local temporary_file
  temporary_file="$(mktemp)"
  grep -v "^$1=" "${env_file}" >"${temporary_file}" || true
  printf '%s=%s\n' "$1" "$2" >>"${temporary_file}"
  cat "${temporary_file}" >"${env_file}"
  rm -f "${temporary_file}"
}

cd "${app_directory}"
upsert_env "DOMAIN_NAME" "${api_domain}"
upsert_env "S3_DOMAIN_NAME" "${s3_domain}"
[[ -z "${admin_domain}" ]] || upsert_env "ADMIN_DOMAIN_NAME" "${admin_domain}"
docker compose up -d --force-recreate nginx

domain_arguments=(--domain "${api_domain}" --domain "${s3_domain}")
[[ -z "${admin_domain}" ]] || domain_arguments+=(--domain "${admin_domain}")

docker compose run --rm certbot certonly \
  --webroot \
  --webroot-path /var/www/certbot \
  --cert-name "${api_domain}" \
  --expand \
  "${domain_arguments[@]}" \
  --email "${email}" \
  --agree-tos \
  --non-interactive

upsert_env "NGINX_SSL_CERTIFICATE" "/etc/letsencrypt/live/${api_domain}/fullchain.pem"
upsert_env "NGINX_SSL_CERTIFICATE_KEY" "/etc/letsencrypt/live/${api_domain}/privkey.pem"
upsert_env "S3_PUBLIC_ENDPOINT_URL" "https://${s3_domain}"
docker compose up -d --force-recreate nginx app worker

cat >"/etc/cron.d/${project_name}-development-certbot" <<CRON
17 3 * * * root cd ${app_directory} && /usr/bin/docker compose run --rm certbot renew --quiet && /usr/bin/docker compose exec -T nginx nginx -s reload
CRON
chmod 0644 "/etc/cron.d/${project_name}-development-certbot"

curl --fail --silent --show-error --retry 10 --retry-delay 3 --retry-connrefused \
  "https://${api_domain}/health"
echo
