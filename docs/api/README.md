# API contract copy

- `openapi.yaml` and `error-registry.json` are generated copies of the Kezin contract; never edit them by hand.
- Sync: `make contract-sync` copies the working-tree state (committed or not) of the newest `architecture-Kezin-*/contracts` folder of the Kezin repository; override it with `CONTRACTS_DIR=<path>`.
- Check: `make contract-check` gates the served operations; `make contract-diff` prints the full oasdiff changelog and never fails on differences.
- The check is manual: no CI job runs it. Run it before finishing a change that adds or alters routes.
- The check fails on oasdiff ERR-level differences in compared operations, on a served operation the contract lacks, and on a `docs/api` copy that differs from a reachable contracts folder; WARN and INFO differences are printed only.
- Skipped operations (template routes and `/health*`) are listed in `tool/contracts/contract_exclusions.py`; the template list only shrinks.
- Both targets need Docker. The first run needs `docker pull tufin/oasdiff:v1.39.0`; the Docker-backed tests skip until the image is present.
- Both targets build the app from `config/run/config.example.env` with `ENVIRONMENT=test`, so no development env file is needed.
