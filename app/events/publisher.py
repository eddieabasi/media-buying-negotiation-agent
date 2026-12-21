"""Publish negotiation turn events to logs or Pub/Sub."""

from __future__ import annotations

import json
import logging
from typing import Any, Protocol

from app.config import Settings

logger = logging.getLogger("negotiation.events")


class EventPublisher(Protocol):
    name: str

    async def publish(self, event: dict[str, Any]) -> None: ...


class LogEventPublisher:
    name = "disabled"

    async def publish(self, event: dict[str, Any]) -> None:
        logger.info("negotiation_event %s", json.dumps(event, default=str))


class PubSubEventPublisher:
    name = "pubsub"

    def __init__(self, project_id: str, topic: str) -> None:
        from google.cloud import pubsub_v1

        self._publisher = pubsub_v1.PublisherClient()
        self._topic_path = self._publisher.topic_path(project_id, topic)

    async def publish(self, event: dict[str, Any]) -> None:
        payload = json.dumps(event, default=str).encode("utf-8")
        future = self._publisher.publish(self._topic_path, payload)
        future.result(timeout=10)
        logger.info("published negotiation event to %s", self._topic_path)


def build_publisher(settings: Settings) -> EventPublisher:
    if settings.pubsub_enabled:
        if not settings.google_cloud_project:
            raise RuntimeError("GOOGLE_CLOUD_PROJECT is required when PUBSUB_ENABLED=true")
        return PubSubEventPublisher(settings.google_cloud_project, settings.pubsub_topic)
    return LogEventPublisher()
