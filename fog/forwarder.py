from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.session import Session

from fog.outbox import OutboxRecord, SqliteOutbox
from shared.api_auth import api_key_headers

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FlushResult:
    attempted: int = 0
    sent: int = 0
    failed: int = 0


class CloudForwarder:
    """Drains due events from SqliteOutbox and POSTs them to Cloud API Gateway."""

    def __init__(
        self,
        outbox: SqliteOutbox,
        api_gateway_url: str = "",
        aws_region: str = "us-east-1",
        sign_requests: bool | None = None,
        timeout_seconds: float = 5.0,
        batch_size: int = 50,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.outbox = outbox
        self.api_gateway_url = api_gateway_url.rstrip("/")
        self.link_up = True
        self.aws_region = aws_region
        self.timeout_seconds = timeout_seconds
        self.batch_size = batch_size

        if sign_requests is None:
            self.sign_requests = "amazonaws.com" in self.api_gateway_url
        else:
            self.sign_requests = sign_requests

        self.requests = 0
        self.bytes_sent = 0
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._session = Session() if self.sign_requests else None

    @property
    def target_url(self) -> str:
        if not self.api_gateway_url:
            return ""
        return f"{self.api_gateway_url}/v1/events"

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def flush_once(self, now: float | None = None) -> FlushResult:
        """Attempt to send due events from outbox. No-op when api_gateway_url is empty."""
        url = self.target_url
        if not url or not self.link_up:
            return FlushResult()

        records = await self.outbox.fetch_due(limit=self.batch_size, now=now)
        sent = 0
        failed = 0

        for record in records:
            ok, err = await self._send_record(url, record)
            if ok:
                await self.outbox.mark_sent(record.event_id)
                sent += 1
            else:
                await self.outbox.mark_failed(record.event_id, err, now=now)
                failed += 1

        return FlushResult(attempted=len(records), sent=sent, failed=failed)

    async def _send_record(self, url: str, record: OutboxRecord) -> tuple[bool, str]:
        headers = {"Content-Type": "application/json", **api_key_headers()}
        if self.sign_requests:
            signed_headers = self._sign_headers(url, record.payload, headers)
            if signed_headers is not None:
                headers = signed_headers

        self.requests += 1
        self.bytes_sent += len(record.payload.encode())
        try:
            response = await self._client.post(
                url,
                content=record.payload,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            logger.warning("Forwarder network error for %s: %s", record.event_id, exc)
            return False, str(exc)

        if 200 <= response.status_code < 300:
            return True, ""

        # Client errors other than 429 are still retried up to inspection/logging
        err = f"HTTP {response.status_code}: {response.text[:200]}"
        logger.warning("Forwarder rejected %s -> %s", record.event_id, err)
        return False, err

    def _sign_headers(
        self,
        url: str,
        body: str,
        headers: dict[str, str],
    ) -> dict[str, str] | None:
        if self._session is None:
            return None
        credentials = self._session.get_credentials()
        if credentials is None:
            logger.warning("SigV4 requested but no AWS credentials available; sending unsigned")
            return None
        frozen = credentials.get_frozen_credentials()
        aws_req = AWSRequest(method="POST", url=url, data=body, headers=dict(headers))
        SigV4Auth(frozen, "execute-api", self.aws_region).add_auth(aws_req)
        return dict(aws_req.headers)
