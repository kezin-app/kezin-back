from app.common.contracts.catalogs import CatalogItemValue, CatalogReader
from app.common.localization.service import get_locale, translate
from app.common.pagination.exceptions import InvalidSortKeyError
from app.modules.analytics.application.dto import EventMetricItem, EventMetricsQuery
from app.modules.analytics.domain.entities import EventMetricFilter, MetricsOrder, MetricsWindow
from app.modules.analytics.domain.interfaces.repositories import EventMetricRepository
from app.modules.analytics.domain.rules.metrics_query import EVENT_SORT_KEYS, metrics_period


async def collect_event_metrics(
    event_metrics: EventMetricRepository,
    catalogs: CatalogReader,
    query: EventMetricsQuery,
    order: MetricsOrder,
    window: MetricsWindow,
) -> tuple[list[EventMetricItem], int]:
    """The per-event rows of the Metrics screen with their category in the request language, and
    their number: the screen list reads one page, the CSV export (`block=events`) every row
    (BRQ-13 S8 steps 2-5, R14). The event id is the only identifier. A category the catalog no
    longer knows is named with the localized fallback text. Raises `ANALYTICS_RANGE_INVALID` and
    `INVALID_SORT_KEY`."""
    period = metrics_period(query.first_day, query.last_day)
    if order.sort_key not in EVENT_SORT_KEYS:
        raise InvalidSortKeyError(order.sort_key, list(EVENT_SORT_KEYS))
    metrics, total = await event_metrics.list_metrics(
        EventMetricFilter(
            period=period,
            event_type=query.event_type,
            category_id=query.category_id,
            recording_status=query.recording_status,
        ),
        order,
        window,
    )
    category_ids = list(dict.fromkeys(metric.category_id for metric in metrics))
    categories = await catalogs.get_categories(category_ids, get_locale())
    items = [
        EventMetricItem(
            metric=metric,
            category=categories.get(metric.category_id)
            or CatalogItemValue(
                id=metric.category_id,
                name=translate("analytics_category_unknown"),
                slug="",
                is_active=False,
            ),
        )
        for metric in metrics
    ]
    return items, total
