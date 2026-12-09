# Deploy the development backend to one VM over SSH

A free alternative to the AWS path in `deploy.md`. One Ubuntu VM (for example Oracle Cloud Always Free,
Ampere A1) runs the whole stack with Docker Compose: nginx, API, worker, PostgreSQL with PostGIS, Redis
and a SeaweedFS S3 store. The image is built on the VM from the pushed source, so no registry is needed.

Files: `deploy/vm/` (`docker-compose.yml`, `nginx/`, `bootstrap.sh`, `rollout.sh`, `enable_https.sh`) and
`.github/workflows/deploy-vm.yml`. The AWS files are untouched.

## 1. VM

- Ubuntu 24.04, shape `VM.Standard.A1.Flex`, 2 OCPU, 12 GB RAM, public IP.
- Cloud firewall (Oracle: VCN security list): allow TCP 22, 80 and 443.
- The SSH user needs passwordless `sudo` (`ubuntu` on Oracle images).

## 2. DNS

Two A records to the VM IP, for example `dev-api.example.com` and `dev-s3.example.com`. The second name
serves presigned upload URLs; both share one certificate. A free name works (DuckDNS, `nip.io`).

For the admin web add a third record, `dev-admin.example.com`. The staff refresh cookie is `SameSite=Strict`,
so the admin and the API must be on the same site: use subdomains of one domain you own. Names under a
public suffix such as `duckdns.org` or `nip.io` are different sites, and staff sign-in will not stay open.

## 3. GitHub

Environment `development` with:

| Kind | Name | Value |
| --- | --- | --- |
| secret | `VM_HOST` | VM public IP |
| secret | `VM_USER` | SSH user |
| secret | `VM_SSH_PRIVATE_KEY` | private key of the deploy key pair |
| secret | `VM_SSH_KNOWN_HOSTS` | output of `ssh-keyscan -t ed25519 <VM_IP>`, checked against the host fingerprint |
| variable | `DEV_CORS_ALLOWED_ORIGINS` | optional, comma-separated origins of the admin web, e.g. `https://dev-admin.example.com` |
| variable | `DEV_CORS_ALLOW_CREDENTIALS` | `true` when the admin web is used (the staff refresh cookie needs it) |
| variable | `DEV_ADMIN_APP_BASE_URL` | optional, https URL of the admin web |
| variable | `DEV_DEPLOY_HEALTH_URL` | optional, `https://dev-api.example.com/health` |

## 4. Deploy

Run the workflow `Deploy Backend to VM` from the Actions tab (any branch), or push a tag `vm-dev-<n>`.
It validates, uploads the source, and runs `rollout.sh` on the VM: bootstrap (Docker, `.env`, compose
files), build the image `kezin-back:<sha>`, `alembic upgrade head`, S3 buckets, API and worker, health
check, automatic rollback to the previous image on failure.

The first run creates `/opt/kezin-back-development/.env` from `config/run/config.example.env` with random
secrets. Providers stay `fake` and `ENVIRONMENT=development`, so SMS sign-in uses `DEV_OTP_CODE`, a random
six-digit code created on the first run:

```bash
sudo grep DEV_OTP_CODE /opt/kezin-back-development/.env
```

Anyone with the code can sign in as any phone number: keep the server URL and the code inside the team.

## 5. HTTPS

After DNS resolves to the VM, once:

```bash
sudo bash /opt/kezin-back-development/src/deploy/vm/enable_https.sh dev-api.example.com dev-s3.example.com you@example.com dev-admin.example.com
```

The fourth argument (the admin domain) is optional; run the script again with it later to add the admin
name to the certificate. It issues one Let's Encrypt certificate for all names, sets `S3_PUBLIC_ENDPOINT_URL`, restarts the
stack and installs daily renewal.

## 6. Admin web

nginx serves the admin from `/opt/kezin-back-development/admin/current`, a symlink to
`admin/releases/<sha>`; the last three releases are kept. The Flutter workflow `Admin Deploy to VM` in
`kezin-front` (`.github/workflows/admin-deploy-vm.yml`) builds `apps/admin_app`, uploads it over SSH and
switches the link. Run it from the Actions tab or push a tag `admin-vm-dev-<n>`. Its `development`
environment has the same four SSH secrets as above and:

| Kind | Name | Value |
| --- | --- | --- |
| variable | `ADMIN_VM_API_URL` | `https://dev-api.example.com` (no path) |
| variable | `ADMIN_VM_PUBLIC_URL` | optional, `https://dev-admin.example.com`, checked after the deploy |

Order: deploy the backend, run `enable_https.sh` with the admin domain, set `DEV_ADMIN_APP_BASE_URL`,
`DEV_CORS_ALLOWED_ORIGINS` and `DEV_CORS_ALLOW_CREDENTIALS`, deploy the backend again so `.env` picks them
up, then run the admin workflow. The first staff account:

```bash
cd /opt/kezin-back-development
sudo docker compose run --rm -v ./src/tool:/app/tool:ro app \
  python -m tool.local.create_first_super_admin --email you@example.com
```

The image does not ship `tool/`, so the command mounts it from the uploaded source (as `s3-init` does). It prints a one-time link that
opens `<ADMIN_APP_BASE_URL>/setup-password?token=...`.

## 7. Operations

```bash
cd /opt/kezin-back-development
sudo docker compose ps
sudo docker compose logs -f app worker
sudo bash src/deploy/vm/rollout.sh rollback <previous-sha>   # image must still be on the VM (last 4 kept)
```

Notes:

- PostgreSQL runs `imresamu/postgis:18-3.6` (ARM-capable); local development uses 19. Set `POSTGIS_IMAGE` in
  `.env` to change it. A new major version needs a dump and restore.
- A rollback does not undo migrations; keep migrations backward compatible for one release.
- Data lives in Docker volumes on the VM. Back up `postgres_data` and `s3_data` before relying on them.

## Demo data

`tool/local/seed_demo_data.py` fills a development server with users, places and events through the
API. It runs from your machine, needs `DEV_OTP_CODE` and a staff account, and refuses a host that is
not `localhost` or `dev-*`. It turns `events.pilot_pre_review_enabled` off while it creates events and
on again afterwards. A rerun reuses the same users, places and events.

```bash
python3 tool/local/seed_demo_data.py --api-url https://dev-api.bakberdi.dev --admin-email <staff e-mail>
```

### Places

`tool/local/seed_places.py` loads the Almaty places of `seed/places/places.json` (mountains, trails,
parks, libraries, cafes, museums, sports venues) through the admin API. It needs a staff account,
accepts only `localhost` and `dev-*` hosts and skips places that already exist, so a rerun after
adding items creates only the new ones. `--update-texts` also rewrites the descriptions, directions and
access notes of the existing places from the file. Some opening hours in the file are estimates; see
`seed/places/README.md`.

```bash
python3 -m tool.local.seed_places --api-url https://dev-api.bakberdi.dev --admin-email <staff e-mail>
```

For a new staff account, add `--setup-link '<link>'`; the password you type becomes its password
(at least 12 characters). The first super admin is created on the VM:

```bash
cd /opt/kezin-back-development
sudo docker compose run --rm -v ./src/tool:/app/tool:ro app python -m tool.local.create_first_super_admin --email <staff e-mail>
```
