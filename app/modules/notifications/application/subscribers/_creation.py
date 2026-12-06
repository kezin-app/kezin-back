from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.application.dto import NotificationCreation, NotificationDeps


def creation_for(deps: NotificationDeps, session: AsyncSession) -> NotificationCreation:
    """What `create_notification` needs, over the session of one delivery."""
    return NotificationCreation(
        deps.notifications_for(session),
        deps.settings_for(session),
        deps.accounts_for(session),
        deps.blocks_for(session),
        deps.outbox_for(session),
        deps.clock,
    )
