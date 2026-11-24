# Deploy backend to two EC2 instances

## Target architecture

```text
                         protected main
                               |
                 +-------------+-------------+
                 |                           |
          vX.Y.Z-dev.N                   vX.Y.Z
                 |                           |
                 v                           v
          Development EC2               Production EC2
  nginx                                  nginx
  Uvicorn/FastAPI                        Uvicorn/FastAPI
  PostgreSQL                             PostgreSQL
  Redis                                  Redis
```

Each environment is one independent EC2 instance with its own Docker volumes and server-local
secrets. The reusable Terraform root under `infra/terraform` manages the AWS platform, private ECR
repository, least-privilege image publish/pull roles, and GitHub Actions configuration. Images are
published only to private ECR and EC2 authenticates with its instance role before every pull.

## 1. Provision or adopt infrastructure

Follow `infra/terraform/README.md`.

For a new project, Terraform creates the VPC, two EC2 instances, Elastic IPs, IAM roles, ECR, and
GitHub environments. For this existing project, use `terraform.current.tfvars.example` so the
declarative imports adopt the active resources without recreating them.

## 2. Verify the two EC2 instances

Use Amazon Linux 2023 or Ubuntu. Assign a stable Elastic IP to each instance.

Each Security Group should allow:

| Port | Source |
| --- | --- |
| `80` | `0.0.0.0/0` |
| `443` | `0.0.0.0/0` |
| `22` | Optional; only your trusted IP as `/32` |

Do not open PostgreSQL `5432`, Redis `6379`, or Uvicorn `8000` in the Security Group.

Attach an EC2 IAM role containing:

```text
AmazonSSMManagedInstanceCore
```

Verify both instances appear as managed nodes in AWS Systems Manager.

## 3. Configure GitHub

Follow `.github/docs/github-actions.md`.

Terraform manages this configuration:

```text
Secret:
  AWS_ROLE_TO_ASSUME

Repository variables:
  AWS_REGION
  AWS_ECR_PUBLISH_ROLE_ARN
  ECR_REPOSITORY_URI
  PROJECT_NAME=mobile-app-backend

GitHub environment development:
  EC2_INSTANCE_ID=<development-instance-id>

GitHub environment production:
  EC2_INSTANCE_ID=<production-instance-id>
```

No long-lived registry password is stored in GitHub or on EC2. GitHub publishes through OIDC and
each EC2 instance obtains a short-lived ECR authorization token from its instance profile, pulls
the image, and logs Docker out again.

## 4. First deployment

Merge changes into protected `main` through a pull request. Direct pushes to `main` are rejected.
Create the first development release from current `main` HEAD:

```bash
git switch main
git pull --ff-only
git tag -a v1.0.0-dev.1 -m "Development release v1.0.0-dev.1"
git push origin v1.0.0-dev.1
```

The first successful workflow will bootstrap the development EC2 automatically.

After development proof, release the same current `main` commit to production:

```bash
git tag -a v1.0.0 -m "Production release v1.0.0"
git push origin v1.0.0
```

Runtime directories:

```text
/opt/mobile-app-backend-development
/opt/mobile-app-backend-production
```

The first deployment creates `.env` with random values for:

```text
JWT_SECRET_KEY
POSTGRES_PASSWORD
```

It never uploads local `config.production.env`. Remote development and production
receive OTP SMTP settings from GitHub Actions repository variables and encrypted
repository secrets. Local startup keeps `OTP_EMAIL_ENABLED=false` and does not
require SMTP.

## 5. Configure each server

Configure these repository variables in GitHub Actions:

```env
SMTP_HOST=...
SMTP_PORT=465
SMTP_SENDER_NAME=OTP sender
SMTP_USE_TLS=false
SMTP_USE_SSL=true
```

Configure these encrypted repository secrets:

```text
SMTP_USERNAME
SMTP_PASSWORD
SMTP_SENDER_EMAIL
SUPER_ADMIN_EMAIL
```

Every tag deployment applies them to the target EC2 `.env`, enables
`OTP_EMAIL_ENABLED=true`, restarts the exact approved image, and idempotently
creates or promotes `SUPER_ADMIN_EMAIL` to the `super_admin` role. CORS origins
remain target-specific repository secrets. Local startup does not require
`SUPER_ADMIN_EMAIL`.

## 6. Domain and HTTPS

Create DNS A records:

```text
dev-api.example.com -> development Elastic IP
api.example.com     -> production Elastic IP
```

Wait until DNS resolves to the correct instance, then run the helper installed by deployment:

```bash
sudo /opt/mobile-app-backend-development/enable_https.sh \
  development \
  dev-api.example.com \
  admin@example.com

sudo /opt/mobile-app-backend-production/enable_https.sh \
  production \
  api.example.com \
  admin@example.com
```

The helper obtains a Let's Encrypt certificate, switches nginx to it, installs daily renewal,
and checks `/health`.

## 7. Normal releases

Development:

```text
vX.Y.Z-dev.N on current main HEAD -> checks -> immutable digest -> development
```

Production:

```text
vX.Y.Z on current main HEAD -> checks -> immutable digest -> production
```

For rollback, manually run `Deploy Backend to EC2` with the approved immutable reference:

```text
<repository>@sha256:<digest>
```

## 8. Operations

Inspect an environment:

```bash
cd /opt/mobile-app-backend-production
sudo docker compose ps
sudo docker compose logs -f app
sudo docker compose logs -f nginx
curl https://api.example.com/health
```

Database, Redis, and uploads are stored on that instance in Docker volumes. Configure EC2
snapshots and database backups before relying on this layout for production data.

## Local development and validation

Prerequisites: Docker and Python 3.15. The exact version is in `.python-version`; `make install`
takes `python3.15` from `PATH` or from `uv` (`uv python install 3.15.2`).

```bash
make install   # virtual environment with the pinned dependencies
make up        # build the image and start the local stack
make validate  # format check, ruff, mypy, unit tests
make test-all  # unit and integration tests
```

### Local stack

`make up` runs `compose.local.yml` under the Compose project `kezin-back`. On the first run it
copies `config/run/config.example.env` to the git-ignored `config/run/config.development.env`.
Every run builds the image `kezin-back:local`, applies the Alembic migrations (`migrate`), creates
the `kezin-media` bucket with its CORS rule (`s3-init`) and waits until every service is healthy.
The API starts only after `migrate` and `s3-init` succeed; a failed migration fails `make up`.

| Service | Image | Host address | Port key |
| --- | --- | --- | --- |
| `api` | `kezin-back:local` | `http://127.0.0.1:18000` | `API_HOST_PORT` |
| `postgres` | `postgis/postgis:19-3.7` | `127.0.0.1:15432`, database `kezin` | `POSTGRES_HOST_PORT` |
| `redis` | `redis:8.12.0-alpine` | `127.0.0.1:16379` | `REDIS_HOST_PORT` |
| `s3` | `chrislusf/seaweedfs:4.55` | `http://127.0.0.1:18333`, bucket `kezin-media` | `S3_HOST_PORT` |

Host ports are bound to `127.0.0.1`. Change one by editing its key in
`config/run/config.development.env` and running `make up` again. Containers reach each other by
service name on the standard ports, so `POSTGRES_PORT` and `REDIS_PORT` in the env file stay
`5432` and `6379`; the Makefile passes the host ports to commands that run on the host.

The PostGIS image is published for `linux/amd64` only and runs under emulation on Apple Silicon.

| Command | Does |
| --- | --- |
| `make up` (alias `make dev`) | Build the image, start the stack, wait until it is healthy |
| `make down` (alias `make stop`) | Stop the stack and keep its volumes |
| `make reset` | Stop the stack and delete its volumes; the next `make up` starts from empty stores |
| `make logs` | Follow the logs of every service; `SERVICE=api` follows one |
| `make migrate` | Rebuild the image and run `alembic upgrade head` in the stack |
| `make migration NAME=add_table` | Autogenerate the next revision against the stack database |
| `make run` | Run Uvicorn on the host with reload against the stack's PostgreSQL and Redis (`RUN_HOST` and `RUN_PORT`, default `127.0.0.1:18001`) |

Health endpoints:

```bash
curl http://127.0.0.1:18000/health        # liveness, no dependency access
curl http://127.0.0.1:18000/health/ready  # PostgreSQL and Redis; 503 when one is unavailable
```

### Schema migrations

Alembic owns the schema; the application never creates or alters tables. Revisions live in
`migrations/versions` as one linear history with ordered ids (`0001_baseline`, `0002_...`).

To change the schema, edit the SQLAlchemy models, start and migrate the stack (`make up`), run
`make migration NAME=short_name`, review the generated file and apply it with `make up` or
`make migrate`. The revision id is assigned automatically and is limited to 32 characters.

### Tests

`make test-all` starts the stack's PostgreSQL and Redis when they are not running, creates the
database `kezin_test` and runs every test. Integration tests migrate `kezin_test` with
`alembic upgrade head`, truncate its tables between tests and use Redis database `1`; the
development data in `kezin` and Redis database `0` is not touched. `make test-up` prepares the
same stores without running tests, for `make test-integration` and `make runtime-check`.
