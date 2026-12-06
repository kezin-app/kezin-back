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

## 3. GitHub

Environment `development` with:

| Kind | Name | Value |
| --- | --- | --- |
| secret | `VM_HOST` | VM public IP |
| secret | `VM_USER` | SSH user |
| secret | `VM_SSH_PRIVATE_KEY` | private key of the deploy key pair |
| secret | `VM_SSH_KNOWN_HOSTS` | output of `ssh-keyscan -t ed25519 <VM_IP>`, checked against the host fingerprint |
| variable | `DEV_CORS_ALLOWED_ORIGINS` | optional, comma-separated origins of the admin web |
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
sudo bash /opt/kezin-back-development/src/deploy/vm/enable_https.sh dev-api.example.com dev-s3.example.com you@example.com
```

It issues one Let's Encrypt certificate for both names, sets `S3_PUBLIC_ENDPOINT_URL`, restarts the
stack and installs daily renewal.

## 6. Operations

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
