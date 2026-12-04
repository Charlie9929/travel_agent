import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.city_scope import MUNICIPALITIES, canonical_city_adcode
from app.core.errors import AppError


class AmapClient:
    RATE_LIMIT_INFOCODES = {"10004", "10014", "10015", "10019", "10020", "10021"}

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 10.0,
        min_interval_seconds: float = 1.1,
        route_min_interval_seconds: float = 0.42,
        rate_limit_retries: int = 3,
        poi_cache_ttl_seconds: float = 86400.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.min_interval_seconds = min_interval_seconds
        self.route_min_interval_seconds = route_min_interval_seconds
        self.rate_limit_retries = rate_limit_retries
        self.poi_cache_ttl_seconds = poi_cache_ttl_seconds
        self._last_request_at: dict[str, float] = {}
        self._rate_locks: dict[str, asyncio.Lock] = {}
        self._poi_cache: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
        self._poi_inflight: dict[tuple[str, str], asyncio.Task[dict[str, Any]]] = {}
        self._district_cache: dict[str, Any] | None = None

    def _require_key(self) -> None:
        if not self.api_key:
            raise AppError("AMAP_NOT_CONFIGURED", "未配置高德 Web 服务 API Key", status_code=503)

    async def search_poi(self, *, keyword: str, city: str) -> dict[str, Any]:
        self._require_key()
        cache_key = (city.strip().casefold(), keyword.strip().casefold())
        cached = self._poi_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] <= self.poi_cache_ttl_seconds:
            return {**cached[1], "cache_hit": True}
        if cached:
            self._poi_cache.pop(cache_key, None)

        task = self._poi_inflight.get(cache_key)
        if task is None:
            task = asyncio.create_task(self._fetch_poi(keyword=keyword, city=city))
            self._poi_inflight[cache_key] = task
        try:
            return await task
        finally:
            if self._poi_inflight.get(cache_key) is task:
                self._poi_inflight.pop(cache_key, None)

    async def _fetch_poi(self, *, keyword: str, city: str) -> dict[str, Any]:
        cache_key = (city.strip().casefold(), keyword.strip().casefold())

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            body = await self._search_poi_with_retry(client=client, keyword=keyword, city=city)
        pois = []
        for poi in body.get("pois", []):
            lng, lat = (poi.get("location") or ",").split(",", maxsplit=1)
            biz_ext = poi.get("biz_ext") if isinstance(poi.get("biz_ext"), dict) else {}
            business = poi.get("business") if isinstance(poi.get("business"), dict) else {}
            raw_cost = biz_ext.get("cost") or business.get("cost")
            try:
                average_cost = float(raw_cost) if raw_cost not in (None, "", []) else None
            except (TypeError, ValueError):
                average_cost = None
            pois.append(
                {
                    "poi_id": poi.get("id"),
                    "name": poi.get("name"),
                    "address": poi.get("address") or None,
                    "type": poi.get("type") or None,
                    "adcode": poi.get("adcode") or None,
                    "province": poi.get("pname") or None,
                    "city": poi.get("cityname") or None,
                    "district": poi.get("adname") or None,
                    "longitude": float(lng) if lng else None,
                    "latitude": float(lat) if lat else None,
                    "open_hours": biz_ext.get("open_time")
                    or business.get("opentime_today")
                    or business.get("opentime_week"),
                    "business_status": business.get("business_status")
                    or biz_ext.get("business_status")
                    or poi.get("business_status"),
                    "average_cost": average_cost,
                    "telephone": poi.get("tel") or business.get("tel"),
                }
            )
        result = {"items": pois, "provider": "amap", "queried_at": datetime.now(UTC)}
        self._poi_cache[cache_key] = (time.monotonic(), result)
        return result

    async def districts(self) -> dict[str, Any]:
        """Return province -> city/region options with canonical AMap adcodes."""
        self._require_key()
        if self._district_cache is not None:
            return self._district_cache
        await self._wait_for_rate_slot()
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(
                    f"{self.base_url}/v3/config/district",
                    params={
                        "key": self.api_key,
                        "keywords": "中国",
                        "subdistrict": 2,
                        "extensions": "base",
                        "output": "JSON",
                    },
                )
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise AppError("AMAP_TIMEOUT", "行政区划查询超时", status_code=502) from exc
        except httpx.HTTPError as exc:
            raise AppError("AMAP_UNAVAILABLE", "行政区划服务不可用", status_code=502) from exc
        body = response.json()
        if body.get("status") != "1":
            raise AppError(
                "AMAP_ERROR",
                body.get("info", "行政区划查询失败"),
                status_code=502,
                detail={"infocode": body.get("infocode")},
            )
        result = {
            "items": self._normalize_district_tree(body),
            "provider": "amap",
            "queried_at": datetime.now(UTC),
        }
        self._district_cache = result
        return result

    @staticmethod
    def _normalize_district_tree(body: dict[str, Any]) -> list[dict[str, Any]]:
        countries = body.get("districts") or []
        provinces = countries[0].get("districts") or [] if countries else []
        result: list[dict[str, Any]] = []
        for province in provinces:
            province_name = str(province.get("name") or "").strip()
            province_adcode = str(province.get("adcode") or "").strip()
            if not province_name or len(province_adcode) != 6:
                continue
            children = province.get("districts") or []
            # AMap may expose a synthetic city child such as
            # "北京城区/110100".  That code is unsuitable as the citylimit of
            # a POI query and can yield results from other provinces.  A direct
            # municipality is itself the selectable city and must use its
            # province-level adcode.
            if province_adcode in {item[1] for item in MUNICIPALITIES.values()}:
                cities = [{"name": province_name, "adcode": province_adcode}]
            else:
                cities = [
                    {
                        "name": str(city.get("name") or "").strip(),
                        "adcode": str(city.get("adcode") or "").strip(),
                    }
                    for city in children
                    if city.get("level") == "city"
                    and str(city.get("name") or "").strip()
                    and len(str(city.get("adcode") or "").strip()) == 6
                ]
            # Municipalities, Hong Kong, Macao and Taiwan may have districts
            # directly below the province level. They are one selectable region.
            if not cities:
                cities = [{"name": province_name, "adcode": province_adcode}]
            cities.sort(key=lambda item: item["adcode"])
            result.append(
                {
                    "name": province_name,
                    "adcode": province_adcode,
                    "cities": cities,
                }
            )
        result.sort(key=lambda item: item["adcode"])
        return result

    async def _search_poi_with_retry(
        self, *, client: httpx.AsyncClient, keyword: str, city: str
    ) -> dict[str, Any]:
        params = {
            "key": self.api_key,
            "keywords": keyword,
            "city": city,
            "citylimit": "true",
            "offset": 20,
            "page": 1,
            "extensions": "all",
            "output": "JSON",
        }
        for attempt in range(self.rate_limit_retries + 1):
            await self._wait_for_rate_slot()
            try:
                response = await client.get(f"{self.base_url}/v3/place/text", params=params)
                response.raise_for_status()
            except httpx.TimeoutException as exc:
                raise AppError("AMAP_TIMEOUT", "高德地图查询超时", status_code=502) from exc
            except httpx.HTTPError as exc:
                raise AppError("AMAP_UNAVAILABLE", "高德地图服务不可用", status_code=502) from exc

            body = response.json()
            if body.get("status") == "1":
                return body

            infocode = str(body.get("infocode") or "")
            if infocode in self.RATE_LIMIT_INFOCODES and attempt < self.rate_limit_retries:
                await asyncio.sleep(2**attempt)
                continue
            if infocode in self.RATE_LIMIT_INFOCODES:
                raise AppError(
                    "AMAP_RATE_LIMIT",
                    "高德地图调用频率超限，请稍后重试",
                    status_code=429,
                    detail={"infocode": infocode},
                )
            raise AppError(
                "AMAP_ERROR",
                body.get("info", "高德地图查询失败"),
                status_code=502,
                detail={"infocode": infocode},
            )
        raise RuntimeError("unreachable")

    async def _wait_for_rate_slot(self, bucket: str = "default") -> None:
        lock = self._rate_locks.setdefault(bucket, asyncio.Lock())
        interval = (
            self.route_min_interval_seconds
            if bucket in {"walk", "bike", "drive", "transit"}
            else self.min_interval_seconds
        )
        async with lock:
            last_request_at = self._last_request_at.get(bucket, 0.0)
            elapsed = time.monotonic() - last_request_at
            wait_seconds = interval - elapsed
            if wait_seconds > 0:
                await asyncio.sleep(wait_seconds)
            self._last_request_at[bucket] = time.monotonic()

    async def routes(
        self,
        *,
        from_lng: float,
        from_lat: float,
        to_lng: float,
        to_lat: float,
        city_code: str | None = None,
        modes: set[str] | None = None,
    ) -> dict[str, Any]:
        self._require_key()
        origin = f"{from_lng:.6f},{from_lat:.6f}"
        destination = f"{to_lng:.6f},{to_lat:.6f}"
        specs = {
            "walk": ("/v5/direction/walking", {"show_fields": "cost,polyline"}),
            "bike": ("/v5/direction/bicycling", {"show_fields": "cost,polyline"}),
            "drive": (
                "/v5/direction/driving",
                {"show_fields": "cost,polyline", "strategy": 32},
            ),
        }
        requested_modes = set(specs) if modes is None else set(modes) & set(specs)
        results: dict[str, Any] = {}
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            async def fetch_mode(mode: str) -> tuple[str, dict[str, Any]]:
                if mode == "transit":
                    if not city_code:
                        return mode, {"available": False, "reason": "city_code_required"}
                    path = "/v5/direction/transit/integrated"
                    params = {
                        "key": self.api_key,
                        "origin": origin,
                        "destination": destination,
                        "city1": canonical_city_adcode(city_code),
                        "city2": canonical_city_adcode(city_code),
                        "show_fields": "cost,polyline",
                    }
                    transit = True
                else:
                    path, extra = specs[mode]
                    params = {
                        "key": self.api_key,
                        "origin": origin,
                        "destination": destination,
                        **extra,
                    }
                    transit = False
                try:
                    await self._wait_for_rate_slot(mode)
                    response = await client.get(f"{self.base_url}{path}", params=params)
                    response.raise_for_status()
                    return mode, self._normalize_route(response.json(), transit=transit)
                except httpx.HTTPError:
                    return mode, {"available": False}

            fetched = await asyncio.gather(*(fetch_mode(mode) for mode in requested_modes))
            results.update(fetched)
        return {"routes": results, "provider": "amap", "queried_at": datetime.now(UTC)}

    @staticmethod
    def _normalize_route(body: dict[str, Any], *, transit: bool = False) -> dict[str, Any]:
        if body.get("status") != "1":
            return {"available": False, "provider_code": body.get("infocode")}
        route = body.get("route") or {}
        candidates = route.get("transits" if transit else "paths") or []
        if not candidates:
            return {"available": False}
        first = candidates[0]
        cost = first.get("cost") or {}
        duration = cost.get("duration") or first.get("duration")
        return {
            "available": True,
            "distance_m": int(float(first.get("distance", 0))),
            "duration_min": round(float(duration) / 60) if duration else None,
            "path": AmapClient._extract_route_path(first),
        }

    @staticmethod
    def _extract_route_path(candidate: dict[str, Any]) -> list[list[float]]:
        """Collect AMap step polylines in response order for direct map rendering."""
        points: list[list[float]] = []

        def append_polyline(value: str) -> None:
            for raw_point in value.split(";"):
                try:
                    lng_text, lat_text = raw_point.split(",", maxsplit=1)
                    point = [float(lng_text), float(lat_text)]
                except (TypeError, ValueError):
                    continue
                if not points or points[-1] != point:
                    points.append(point)

        def visit(value: Any) -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    if key == "polyline" and isinstance(child, str):
                        append_polyline(child)
                    else:
                        visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(candidate)
        return points
