from __future__ import annotations

import logging
import time
from typing import Any

import httpx
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.session import Session
from state import CampusStateStore

from shared.api_auth import api_key_headers
from shared.time_features import current_time_features

logger = logging.getLogger(__name__)


class CloudProxyClient:
    """Proxies Cloud queries to API Gateway when configured, or falls back to local mock."""

    def __init__(
        self,
        state_store: CampusStateStore,
        api_gateway_url: str = "",
        aws_region: str = "us-east-1",
        sign_requests: bool | None = None,
        fog_urls: dict[str, str] | None = None,
        timeout_seconds: float = 3.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.state_store = state_store
        self.api_gateway_url = api_gateway_url.rstrip("/")
        self.aws_region = aws_region
        self.fog_urls = dict(fog_urls or {})

        if sign_requests is None:
            self.sign_requests = "amazonaws.com" in self.api_gateway_url
        else:
            self.sign_requests = sign_requests

        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._session = Session() if self.sign_requests else None
        self._last_health_check_at: float = 0.0
        self._last_health_ok: bool = False

    @property
    def cloud_enabled(self) -> bool:
        return bool(self.api_gateway_url)

    async def check_cloud_reachable(self, cache_ttl_seconds: float = 15.0) -> bool:
        """Verifica en vivo que API Gateway + query_handler respondan HTTP 2xx (con caché de 15 s)."""
        if not self.cloud_enabled:
            self._last_health_ok = False
            return False

        now = time.monotonic()
        if self._last_health_check_at > 0 and (now - self._last_health_check_at) < cache_ttl_seconds:
            return self._last_health_ok

        url = f"{self.api_gateway_url}/v1/history"
        resp = await self._request("GET", url, params={"limit": 1})
        self._last_health_ok = resp is not None and 200 <= resp.status_code < 300
        self._last_health_check_at = now
        return self._last_health_ok

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def query_history(
        self,
        building_id: str | None = None,
        event_type: str | None = None,
        trace_id: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        if self.cloud_enabled:
            params: dict[str, Any] = {"limit": limit}
            if building_id:
                params["building_id"] = building_id
            if event_type:
                params["event_type"] = event_type
            if trace_id:
                params["trace_id"] = trace_id
            url = f"{self.api_gateway_url}/v1/history"
            resp = await self._request("GET", url, params=params)
            if resp is not None and 200 <= resp.status_code < 300:
                payload = resp.json()
                # Soporta tanto respuesta envolvente {"items": [...]} como lista plana [...]
                items = payload.get("items", []) if isinstance(payload, dict) else list(payload)
                if event_type:
                    items = [i for i in items if i.get("event_type") == event_type]
                if trace_id:
                    items = [i for i in items if i.get("trace_id") == trace_id]
                return {"source": "cloud", "items": items[:limit]}

        items = self.state_store.query_events(
            building_id=building_id,
            event_type=event_type,
            trace_id=trace_id,
            limit=limit,
        )
        return {"source": "local-mock", "items": items}

    async def get_event(self, event_id: str) -> dict[str, Any] | None:
        if self.cloud_enabled:
            url = f"{self.api_gateway_url}/v1/events/{event_id}"
            resp = await self._request("GET", url)
            if resp is not None and resp.status_code == 200:
                return {"source": "cloud", "event": resp.json()}

        event = self.state_store.get_event(event_id)
        if event is None:
            return None
        return {"source": "local-mock", "event": event}

    async def predict_energy(
        self,
        building_id: str,
        features: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Live building state, with any values sent by the caller taking precedence.
        feat = {**self._live_features(building_id), **(features or {})}
        snapshot = self.state_store.get_campus_snapshot()
        building = next(
            (b for b in snapshot["buildings"] if b["building_id"] == building_id),
            None,
        )
        if self.cloud_enabled:
            url = f"{self.api_gateway_url}/v1/predictions"
            resp = await self._request(
                "POST",
                url,
                json_body={"building_id": building_id, "features": feat},
            )
            if resp is not None and 200 <= resp.status_code < 300:
                payload = resp.json()
                payload["source"] = "cloud"
                return payload

        # Local baseline estimate derived from current campus snapshot
        if building is not None:
            baseline = float(building["total_energy_w"])
        else:
            occupancy = float(feat.get("occupancy", 10))
            baseline = round(140.0 + occupancy * 12.0, 2)

        return {
            "source": "local-mock",
            "building_id": building_id,
            "horizon_minutes": 5,
            "predicted_energy_w": round(baseline, 2),
            "model_version": "local-baseline-v0",
            "features_used": list(feat.keys()),
        }

    def _live_features(self, building_id: str) -> dict[str, Any]:
        """Model inputs (see ml/generate_dataset.py) taken from the live snapshot."""
        snapshot = self.state_store.get_campus_snapshot()
        building = next(
            (b for b in snapshot["buildings"] if b["building_id"] == building_id),
            None,
        )
        if building is None or building["avg_temperature"] is None:
            return {}
        return {
            **current_time_features(),
            "co2": building["avg_co2"] or 0.0,
            "occupancy": building["total_occupancy"],
            "temperature": building["avg_temperature"],
            "energy_w": building["total_energy_w"],
            # The control plane keeps no power history, so the lags repeat the current value.
            "energy_lag_1": building["total_energy_w"],
            "energy_lag_2": building["total_energy_w"],
            **{
                f"{kind}_active_ratio": sum(r["actuators"].get(kind, False) for r in building["rooms"])
                / len(building["rooms"])
                for kind in ("ac", "ventilation", "lighting")
            },
        }

    async def fetch_fog_metrics(self) -> dict[str, dict[str, Any]]:
        results: dict[str, dict[str, Any]] = {}
        for fog_id, base_url in self.fog_urls.items():
            url = f"{base_url.rstrip('/')}/metrics"
            try:
                resp = await self._client.get(url)
                if resp.status_code == 200:
                    results[fog_id] = resp.json()
            except httpx.HTTPError:
                continue
        return results

    async def _request(
        self,
        method: str,
        url: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response | None:
        headers: dict[str, str] = api_key_headers()
        body_bytes = b""
        if json_body is not None:
            import json
            body_bytes = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        if self.sign_requests and self._session is not None:
            credentials = self._session.get_credentials()
            if credentials is not None:
                frozen = credentials.get_frozen_credentials()
                aws_req = AWSRequest(
                    method=method,
                    url=url,
                    params=params,
                    data=body_bytes or None,
                    headers=dict(headers),
                )
                SigV4Auth(frozen, "execute-api", self.aws_region).add_auth(aws_req)
                headers = dict(aws_req.headers)

        try:
            return await self._client.request(
                method,
                url,
                params=params,
                content=body_bytes or None,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            logger.warning("Cloud request %s %s failed; using fallback: %s", method, url, exc)
            return None
