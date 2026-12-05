from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Response, status

from app.modules.analytics.api.dependencies import IngestEventsUseCaseDep, ingest_rate_limit
from app.modules.analytics.api.schemas import AnalyticsEventBatchRequest
from app.modules.analytics.domain.entities import CounterOccurrence
from app.modules.analytics.domain.enums import CounterName, CounterPlatform, EventType

router = APIRouter(prefix="/analytics", tags=["analytics"])

# Contract headers of `analytics_ingest_events`. No Authorization and no X-Client-Instance is
# read, so no request can be linked to a person or an install (BRQ-14 R10, AC10).
ClientPlatformHeader = Annotated[
    Literal["ios", "android", "web"] | None,
    Header(
        alias="X-Client-Platform",
        description="Client platform, used for the version gate and per-platform config.",
    ),
]
AppVersionHeader = Annotated[
    str | None,
    Header(
        alias="X-App-Version",
        pattern=r"^\d+\.\d+\.\d+$",
        description="Installed app version (semver). Trace BRQ-01 S9, R15.",
    ),
]


@router.post(
    "/events",
    operation_id="analytics_ingest_events",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Send a batch of anonymous analytics events.",
    dependencies=[Depends(ingest_rate_limit)],
)
async def ingest_events(
    body: AnalyticsEventBatchRequest,
    use_case: IngestEventsUseCaseDep,
    platform: ClientPlatformHeader = None,
    app_version: AppVersionHeader = None,
) -> Response:
    await use_case.execute(
        [
            CounterOccurrence(
                name=CounterName(item.name),
                hour=item.hour,
                screen=item.screen.root if item.screen else None,
                category_id=item.category_id,
                event_type=EventType(item.event_type) if item.event_type else None,
                count=item.count,
            )
            for item in body.events
        ],
        platform=CounterPlatform(platform) if platform else None,
        app_version=app_version,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
