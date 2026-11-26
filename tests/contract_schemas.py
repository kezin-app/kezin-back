from typing import Any

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel

from tool.contracts.contract_exclusions import ROOT_OPERATIONS

# The synthetic template routes of `served_schema(with_template_routes=True)`, skipped the way
# the exclusion list skipped template routes before the template auth was retired.
SYNTHETIC_TEMPLATE_SKIPS: tuple[tuple[str, str], ...] = (
    ("POST", "/v1/auth/login"),
    ("GET", "/v1/users"),
    *ROOT_OPERATIONS,
)


class Widget(BaseModel):
    id: str
    name: str


class WidgetWithoutName(BaseModel):
    id: str


def contract_schema() -> dict[str, Any]:
    return {
        "openapi": "3.1.0",
        "info": {"title": "Synthetic contract", "version": "1.0.0"},
        "servers": [{"url": "https://synthetic.invalid"}],
        "tags": [{"name": "widgets"}],
        "paths": {
            "/v1/widgets/{widget_id}": {
                "parameters": [{"$ref": "#/components/parameters/WidgetId"}],
                "get": {
                    "operationId": "getWidget",
                    "responses": {
                        "200": {
                            "description": "The widget.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Widget"}
                                }
                            },
                        }
                    },
                },
                "delete": {
                    "operationId": "deleteWidget",
                    "security": [{"bearerAuth": []}],
                    "responses": {"204": {"description": "Deleted."}},
                },
            },
            "/v1/gadgets": {
                "get": {
                    "operationId": "listGadgets",
                    "responses": {
                        "200": {
                            "description": "Gadgets.",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "array",
                                        "items": {"$ref": "#/components/schemas/Gadget"},
                                    }
                                }
                            },
                        }
                    },
                }
            },
            "/v1/auth/login": {
                "post": {
                    "operationId": "contractLogin",
                    "responses": {
                        "200": {
                            "description": "Signed in.",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/Widget"}
                                }
                            },
                        }
                    },
                }
            },
        },
        "components": {
            "parameters": {
                "WidgetId": {
                    "name": "widget_id",
                    "in": "path",
                    "required": True,
                    "schema": {"type": "string"},
                }
            },
            "schemas": {
                "Widget": {
                    "type": "object",
                    "required": ["id", "name"],
                    "properties": {
                        "id": {"type": "string"},
                        "name": {"type": "string"},
                        "maker": {"$ref": "#/components/schemas/Maker"},
                    },
                },
                "Maker": {
                    "type": "object",
                    "properties": {"title": {"type": "string"}},
                },
                "Gadget": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {"id": {"type": "string"}},
                },
            },
            "securitySchemes": {
                "bearerAuth": {"type": "http", "scheme": "bearer"},
                "unusedKey": {"type": "apiKey", "in": "header", "name": "X-Synthetic"},
            },
        },
    }


def served_schema(
    *,
    widget_model: type[BaseModel] | None = Widget,
    with_renamed_path_parameter: bool = False,
    with_unknown_route: bool = False,
    with_template_routes: bool = False,
) -> dict[str, Any]:
    application = FastAPI(title="Synthetic service", version="1.0.0")
    router = APIRouter(prefix="/v1")

    if widget_model is not None and not with_renamed_path_parameter:

        @router.get("/widgets/{widget_id}", response_model=widget_model)
        def get_widget(widget_id: str) -> Any:
            return {"id": widget_id, "name": "synthetic"}

    if widget_model is not None and with_renamed_path_parameter:

        @router.get("/widgets/{id}", response_model=widget_model)
        def get_widget_by_renamed_parameter(id: str) -> Any:
            return {"id": id, "name": "synthetic"}

    if with_unknown_route:

        @router.post("/unknown")
        def create_unknown() -> dict[str, str]:
            return {}

    if with_template_routes:

        @router.post("/auth/login", response_model=WidgetWithoutName)
        def login() -> Any:
            return {"id": "synthetic"}

        @router.get("/users")
        def list_users() -> list[str]:
            return []

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/health/ready")
    def ready() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(router)
    return application.openapi()
