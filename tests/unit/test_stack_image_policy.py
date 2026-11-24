from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _services(path: Path, *keys: str) -> dict[str, dict[str, str]]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    for key in keys:
        document = document[key]
    return document


def test_validation_workflow_runs_the_same_store_images_as_the_local_stack() -> None:
    compose_services = _services(ROOT / "compose.local.yml", "services")
    workflow_services = _services(
        ROOT / ".github" / "workflows" / "project-validation.yml",
        "jobs",
        "runtime",
        "services",
    )

    for service in ("postgres", "redis"):
        workflow_image, separator, digest = workflow_services[service]["image"].partition("@")
        assert separator and digest.startswith("sha256:")
        assert workflow_image == compose_services[service]["image"]
