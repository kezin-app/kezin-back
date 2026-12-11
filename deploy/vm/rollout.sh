#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run this script as root." >&2
  exit 1
fi

usage="Usage: rollout.sh <deploy|rollback> <git-sha> [source-archive] [settings-file]"
mode="${1:?${usage}}"
revision="${2:?${usage}}"
source_archive="${3:-}"
settings_file="${4:-}"
project_name="${PROJECT_NAME:-kezin-back}"
environment="development"
app_directory="/opt/${project_name}-${environment}"
source_directory="${app_directory}/src"
state_directory="${app_directory}/.deployment"
current_file="${state_directory}/current-image"
previous_file="${state_directory}/previous-image"
image_repository="kezin-back"
keep_images=4

[[ "${mode}" =~ ^(deploy|rollback)$ ]] || {
  echo "Mode must be deploy or rollback." >&2
  exit 1
}
[[ "${revision}" =~ ^[0-9a-f]{7,40}$ ]] || {
  echo "Revision must be a git commit SHA." >&2
  exit 1
}

read_settings() {
  [[ -n "${settings_file}" && -f "${settings_file}" ]] || return 0
  local key value
  while IFS='=' read -r key value; do
    case "${key}" in
      CORS_ALLOWED_ORIGINS | CORS_ALLOW_CREDENTIALS | ADMIN_APP_BASE_URL)
        [[ "${value}" =~ ^[A-Za-z0-9:/.,_-]*$ ]] || {
          echo "${key} contains unsupported characters." >&2
          exit 1
        }
        export "${key}=${value}"
        ;;
    esac
  done <"${settings_file}"
  rm -f "${settings_file}"
}

set_app_image() {
  local image="$1" temporary_file
  temporary_file="$(mktemp)"
  grep -v '^APP_IMAGE=' "${app_directory}/.env" >"${temporary_file}" || true
  printf 'APP_IMAGE=%s\n' "${image}" >>"${temporary_file}"
  cat "${temporary_file}" >"${app_directory}/.env"
  rm -f "${temporary_file}"
}

wait_until_healthy() {
  cd "${app_directory}"
  for _ in $(seq 1 45); do
    if docker compose exec -T app python -c \
      "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/ready', timeout=3)" \
      >/dev/null 2>&1; then
      return 0
    fi
    sleep 4
  done
  docker compose ps
  docker compose logs --tail=80 migrate s3-init app worker || true
  return 1
}

start_stack() {
  set_app_image "$1"
  cd "${app_directory}"
  docker compose up -d --remove-orphans || return 1
  # nginx resolves the app container only when it starts: without a restart it keeps the address
  # of the replaced container and answers 502.
  docker compose restart nginx
}

remove_old_images() {
  local protected image
  protected="$(cat "${current_file}" "${previous_file}" 2>/dev/null || true)"
  docker image ls "${image_repository}" --format '{{.Repository}}:{{.Tag}}' |
    tail -n +$((keep_images + 1)) |
    while read -r image; do
      grep -qxF "${image}" <<<"${protected}" || docker image rm "${image}" >/dev/null 2>&1 || true
    done
}

install -d -m 0750 "${app_directory}" "${state_directory}"
read_settings

if [[ "${mode}" == "deploy" ]]; then
  [[ -f "${source_archive}" ]] || {
    echo "Source archive is required for deploy." >&2
    exit 1
  }
  rm -rf "${source_directory}.new"
  install -d -m 0750 "${source_directory}.new"
  tar -xzf "${source_archive}" -C "${source_directory}.new"
  rm -f "${source_archive}"
  rm -rf "${source_directory}"
  mv "${source_directory}.new" "${source_directory}"
fi

bash "${source_directory}/deploy/vm/bootstrap.sh"

previous_image=""
[[ -f "${current_file}" ]] && previous_image="$(<"${current_file}")"
target_image="${image_repository}:${revision}"

if [[ "${mode}" == "deploy" ]]; then
  docker build --tag "${target_image}" "${source_directory}"
  printf '%s\n' "${previous_image}" >"${previous_file}"
  if start_stack "${target_image}" && wait_until_healthy; then
    printf '%s\n' "${target_image}" >"${current_file}"
    remove_old_images
    echo "DEPLOYMENT_STATUS=success image=${target_image}"
    exit 0
  fi

  echo "Deployment health failed; rolling back." >&2
  if [[ -n "${previous_image}" ]] && start_stack "${previous_image}" && wait_until_healthy; then
    printf '%s\n' "${previous_image}" >"${current_file}"
    echo "DEPLOYMENT_STATUS=rolled_back image=${previous_image}"
  else
    echo "DEPLOYMENT_STATUS=rollback_failed"
  fi
  exit 1
fi

docker image inspect "${target_image}" >/dev/null 2>&1 || {
  echo "Image ${target_image} is not on this host anymore; run a deploy for that revision." >&2
  exit 1
}
start_stack "${target_image}"
wait_until_healthy
printf '%s\n' "${target_image}" >"${current_file}"
echo "DEPLOYMENT_STATUS=rollback_done image=${target_image}"
