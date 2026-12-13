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
```

Every tag deployment applies them to the target EC2 `.env`, enables
`OTP_EMAIL_ENABLED=true` and restarts the exact approved image. Deploy creates no
staff account: staff accounts arrive with the Web Admin epics. CORS origins
remain target-specific repository secrets.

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
the `kezin-media` bucket and the `kezin-media-test` bucket for tests, both with the same CORS rule
(`s3-init`), and waits until every service is healthy.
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
curl http://127.0.0.1:18000/health/ready  # PostgreSQL, Redis and the S3 bucket; 503 when one is unavailable
```

### Object storage

The API uses one S3 client (`app/core/storage.py`, aiobotocore, path-style addressing, checksums
only when required) configured in `config/run/config.development.env`:

| Key | Local value | Meaning |
| --- | --- | --- |
| `S3_ENDPOINT_URL` | `http://s3:8333` | Endpoint the API uses inside the Compose network; `make run` overrides it with `http://127.0.0.1:$S3_HOST_PORT` |
| `S3_PUBLIC_ENDPOINT_URL` | unset: `http://127.0.0.1:$S3_HOST_PORT` | Endpoint in presigned URLs handed to clients; Compose and `make run` derive it from `S3_HOST_PORT` unless the env file sets it (a device on the LAN needs the machine's address) |
| `S3_REGION`, `S3_BUCKET` | `us-east-1`, `kezin-media` | Region and bucket |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | dev placeholders | Credentials of the SeaweedFS store |
| `S3_PRESIGN_EXPIRE_SECONDS` | `900` | Lifetime of a presigned PUT (15 minutes) |

A presigned PUT is bound to its `Content-Type`: the store answers 403 to another content type and
to an upload after expiry.

### Vendor providers

SMS, push and geocoding are reached through Protocols in `app/common/integrations`; the
implementation is chosen by a setting and bound in `app/core`. Only the logging fakes exist:

| Key | Value | Fake behaviour |
| --- | --- | --- |
| `SMS_PROVIDER` | `fake` | Logs the recipient's last 4 digits and the text with every run of 4 or more digits masked |
| `PUSH_PROVIDER` | `fake` | Logs the device count, notification type and payload keys; never a token |
| `EMAIL_PROVIDER` | `fake` | Logs the recipient with the local part masked (`s***@domain`); never the subject or the body |
| `GEOCODING_PROVIDER` | `fake` | Answers from a fixed Almaty gazetteer; logs the query length, never the text |

The dev OTP is `DEV_OTP_CODE` (`000000`). Any process refuses to start when a provider names
something other than `fake` ("not available yet"), or when a fake or a non-empty `DEV_OTP_CODE`
is configured with an `ENVIRONMENT` other than `development` or `test`.

### Deployment is blocked until real adapters exist

No environment other than `development` or `test` can start yet: the only SMS, push and
geocoding implementations are the fakes, which are refused there, and the deploy Compose file
and `deploy/ec2/bootstrap.sh` provide no S3 store or S3 settings. Deploying needs real SMS,
push and geocoding adapters selectable by `*_PROVIDER`, a production S3 endpoint, and these
settings in the server's env file (all required; the process stops at startup without them):

| Setting | Value in production |
| --- | --- |
| `S3_ENDPOINT_URL` | Endpoint the API uses for the store |
| `S3_PUBLIC_ENDPOINT_URL` | Endpoint clients upload to through presigned URLs |
| `S3_REGION`, `S3_BUCKET` | Region and bucket |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Store credentials |
| `S3_PRESIGN_EXPIRE_SECONDS` | Optional, default `900` |
| `SMS_PROVIDER`, `PUSH_PROVIDER`, `EMAIL_PROVIDER`, `GEOCODING_PROVIDER` | A real adapter's name (none exists yet) |
| `DEV_OTP_CODE` | Empty |
| `INCIDENT_OPERATOR_NAME`, `INCIDENT_OPERATOR_CONTACT` | The operator named in the incident notice to the authorized body; empty values and the placeholders are refused |

The deploy workflow writes the two incident settings into the env file from the GitHub
environment secrets of the same names; while a secret is empty, the value already in the file is
kept.

The deploy Compose file `docker-compose.yml` also lags behind the local stack:

- it runs `postgres:16-alpine`, which has no PostGIS, while the baseline migration
  (`0001_baseline`) creates the `postgis` extension;
- it has no migration step (the local stack's one-shot `migrate`), so nothing applies
  `alembic upgrade head` before the API starts;
- it has no worker service (`python -m app.worker`), so outbox events, subscribers and jobs never
  run;
- its image defaults to `mobile-app-backend:local` (`CONTAINER_IMAGE`), not the
  `kezin-back:local` image that `make up` builds.

### Schema migrations

Alembic owns the schema; the application never creates or alters tables. Revisions live in
`migrations/versions` as one linear history with ordered ids (`0001_baseline`, `0002_...`).

To change the schema, edit the SQLAlchemy models, start and migrate the stack (`make up`), run
`make migration NAME=short_name`, review the generated file and apply it with `make up` or
`make migrate`. The revision id is assigned automatically and is limited to 32 characters.

### Tests

`make test-all` starts the stack's PostgreSQL, Redis and S3 store when they are not running
(building the image first if it is missing, for the one-shot `s3-init`), creates the database
`kezin_test` and runs every test. Integration tests migrate `kezin_test` with
`alembic upgrade head`, truncate its tables between tests and use Redis database `1`; the
development data in `kezin` and Redis database `0` is not touched. Storage tests upload under
`tests/storage/` in the `kezin-media-test` bucket (`TEST_S3_BUCKET`) and delete what they create;
they refuse to run when that bucket is the development `S3_BUCKET`; without
`TEST_S3_ENDPOINT_URL` (CI has no S3 service) they skip, and the Uvicorn smoke checks `/health`
instead of `/health/ready`. `make test-up` prepares the
same stores without running tests, for `make test-integration` and `make runtime-check`.
