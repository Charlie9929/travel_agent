from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx

from app.agent_contracts.business_validation import (
    validate_replan_candidate,
    validate_revision_candidate,
)
from app.agent_contracts.loader import load_itinerary_schema, load_shared_prompt, validate_itinerary
from app.core.config import get_settings
from app.core.errors import AppError
from app.integrations.llm import DeepSeekClient, LLMResult
from app.services.ai_service import (
    REPAIR_INSTRUCTION,
    REPLAN_REPAIR_INSTRUCTION,
    REVISION_REPAIR_INSTRUCTION,
    _complete_replan_candidate,
    _validate_initial_generation_content,
)
from app.services.generation_planning import compile_generation_draft

REPORT_DIR = Path(__file__).resolve().parent / "reports"


@dataclass
class EvalResult:
    task_id: str
    task_type: str
    success: bool
    first_pass_success: bool
    repair_count: int
    latency_ms: int
    input_tokens: int
    output_tokens: int
    error_code: str | None = None
    error_message: str | None = None
    validation_errors: Any | None = None


GENERATE_TASKS = [
    {
        "id": "generate_chengdu_relaxed",
        "city": "成都",
        "days": 2,
        "travelers": 2,
        "budget": 3000,
        "pace": "relaxed",
        "preferences": ["川菜", "博物馆", "少走路"],
        "special": [],
        "requirements": "节奏轻松，每天安排午餐，避免景点堆叠。",
    },
    {
        "id": "generate_shanghai_family",
        "city": "上海",
        "days": 3,
        "travelers": 4,
        "budget": 8000,
        "pace": "moderate",
        "preferences": ["亲子", "城市景观", "博物馆"],
        "special": ["同行有儿童"],
        "requirements": "亲子旅行，避免过晚结束。",
    },
    {
        "id": "generate_shenzhen_rain",
        "city": "深圳",
        "days": 2,
        "travelers": 2,
        "budget": 3500,
        "pace": "moderate",
        "preferences": ["海边", "展馆"],
        "special": ["第二天下午可能下雨，优先室内"],
        "requirements": "第二天下午安排室内活动。",
    },
    {
        "id": "generate_beijing_senior",
        "city": "北京",
        "days": 3,
        "travelers": 3,
        "budget": 7000,
        "pace": "relaxed",
        "preferences": ["历史文化", "经典景点"],
        "special": ["同行有老人，减少步行与频繁换乘"],
        "requirements": "每天最多两个主要景点。",
    },
    {
        "id": "generate_guangzhou_themepark",
        "city": "广州",
        "days": 2,
        "travelers": 2,
        "budget": 5000,
        "pace": "moderate",
        "preferences": ["长隆", "粤菜"],
        "special": [],
        "requirements": "其中一天以长隆园区为主，另一天安排市区。",
    },
    {
        "id": "generate_hangzhou_couple",
        "city": "杭州",
        "days": 2,
        "travelers": 2,
        "budget": 3200,
        "pace": "relaxed",
        "preferences": ["摄影", "西湖", "人文"],
        "special": [],
        "requirements": "适合拍照，保留日落前后的自由时间。",
    },
    {
        "id": "generate_chongqing_budget",
        "city": "重庆",
        "days": 2,
        "travelers": 2,
        "budget": 2000,
        "pace": "moderate",
        "preferences": ["美食", "夜景"],
        "special": ["控制爬坡与跨区往返"],
        "requirements": "严格控制预算，路线尽量集中。",
    },
    {
        "id": "generate_lijiang_guide",
        "city": "丽江",
        "days": 3,
        "travelers": 4,
        "budget": 9000,
        "pace": "relaxed",
        "preferences": ["摄影", "古城", "雪山"],
        "special": ["注意高海拔适应"],
        "requirements": "第一天不要直接安排高强度雪山活动。",
        "guide": "攻略建议：第一天丽江古城，第二天玉龙雪山，第三天束河古镇。",
    },
]

REPLAN_TASKS = [
    ("replan_rain_indoor", 2, "13:00", "第二天下午下雨，把户外活动换成室内展馆。"),
    ("replan_less_walking", 1, "09:00", "同行老人累了，减少今天剩余步行并保留午餐。"),
    ("replan_add_museum", 2, "14:00", "下午增加一个博物馆，必要时删除低优先级活动。"),
    ("replan_early_finish", 1, "13:00", "今天希望十八点前结束，压缩或删除次要活动。"),
]

REVISE_TASKS = [
    ("revise_lower_budget", {"budget_total": 2600}, "把总预算降到 2600 元，尽量少改动。"),
    ("revise_more_indoor", {}, "把第二天下午改为室内活动，其他日期保持不变。"),
    ("revise_relaxed_pace", {"pace": "relaxed"}, "整体节奏改得更轻松，每天减少一个次要活动。"),
    ("revise_food_focus", {}, "增加本地特色餐厅，但保留所有已有核心景点。"),
]


def _trip(task: dict[str, Any]) -> SimpleNamespace:
    start = date(2026, 12, 8)
    return SimpleNamespace(
        agent_trip_id=uuid4(),
        version=1,
        city=task["city"],
        city_adcode=None,
        origin_city=None,
        origin_city_adcode=None,
        start_date=start,
        end_date=start + timedelta(days=task["days"] - 1),
        traveler_count=task["travelers"],
        total_budget=task["budget"],
        preferences={"items": task["preferences"]},
        constraints={
            "pace": task["pace"],
            "party_type": None,
            "items": task["special"],
        },
    )


def _constraints(trip: SimpleNamespace) -> dict[str, Any]:
    return {
        "city": trip.city,
        "city_adcode": None,
        "origin_city": None,
        "origin_city_adcode": None,
        "requires_intercity_transport": False,
        "date_start": trip.start_date.isoformat(),
        "date_end": trip.end_date.isoformat(),
        "traveler_count": trip.traveler_count,
        "budget_total": {
            "amount": float(trip.total_budget),
            "currency": "CNY",
            "price_type": "estimate",
            "source": "manual",
        },
        "preferences": trip.preferences["items"],
        "pace": trip.constraints["pace"],
        "party_type": None,
        "special_constraints": trip.constraints["items"],
    }


def _base_itinerary() -> dict[str, Any]:
    task = {
        "city": "深圳",
        "days": 2,
        "travelers": 2,
        "budget": 5000,
        "pace": "moderate",
        "preferences": ["城市景观", "海边"],
        "special": [],
    }
    trip = _trip(task)
    places = [
        ("深圳博物馆", "深圳博物馆"),
        ("午餐：粤菜", "深圳老字号粤菜馆"),
        ("莲花山公园", "莲花山公园"),
        ("酒店休息", "深圳福田香格里拉大酒店"),
        ("深圳湾公园", "深圳湾公园"),
        ("午餐：海鲜", "蛇口海上世界海鲜餐厅"),
        ("南头古城", "南头古城"),
        ("住宿", "深圳福田香格里拉大酒店"),
    ]
    activity_types = ["poi", "meal", "poi", "hotel", "poi", "meal", "poi", "hotel"]
    durations = [120, 60, 120, 60, 120, 60, 120, 60]
    activities: list[dict[str, Any]] = []
    for index, ((title, location), kind, duration) in enumerate(
        zip(places, activity_types, durations, strict=True), start=1
    ):
        activities.append(
            {
                "activity_id": f"act-{index}",
                "type": kind,
                "title": title,
                "duration_minutes": duration,
                "location": {"name": location, "poi_id": None},
                "cost": {"amount": 80 if kind == "meal" else 0},
                "note": None,
                "open_hours_hint": None,
            }
        )
    raw = {
        "city": "深圳",
        "title": "深圳两日测试行程",
        "days": [
            {
                "date": trip.start_date.isoformat(),
                "day_index": 1,
                "theme": "城市中心",
                "activities": activities[:4],
            },
            {
                "date": trip.end_date.isoformat(),
                "day_index": 2,
                "theme": "滨海与古城",
                "activities": activities[4:],
            },
        ],
    }
    itinerary = compile_generation_draft(raw, trip)
    validate_itinerary(itinerary)
    return itinerary


def _error_payload(exc: Exception) -> tuple[str, str, Any | None]:
    if isinstance(exc, AppError):
        return exc.code, exc.message, exc.detail
    return type(exc).__name__, str(exc), None


async def _call(
    client: DeepSeekClient,
    *,
    system_prompt: str,
    user_payload: dict[str, Any],
    task_id: str,
    prompt_version: str,
    temperature: float,
) -> LLMResult:
    settings = get_settings()
    return await client.generate_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False, default=str),
        schema=load_itinerary_schema(),
        model=settings.deepseek_model,
        prompt_version=prompt_version,
        request_id=f"eval-{task_id}-{uuid4().hex[:8]}",
        timeout_seconds=settings.deepseek_timeout_seconds,
        temperature=temperature,
    )


def _validate_generated(raw: dict[str, Any], trip: SimpleNamespace) -> dict[str, Any]:
    itinerary = compile_generation_draft(raw, trip)
    validate_itinerary(itinerary)
    _validate_initial_generation_content(itinerary)
    return itinerary


async def run_generate(client: DeepSeekClient, task: dict[str, Any]) -> EvalResult:
    started = time.perf_counter()
    trip = _trip(task)
    prompt = load_shared_prompt("itinerary-generation", "v0.4")
    payload = {
        "constraints": _constraints(trip),
        "poi_candidates": [],
        "additional_requirements": task["requirements"],
        "reference_guide": task.get("guide"),
        "fallback_instruction": "只提出可被高德检索的具体真实地点，poi_id 填 null。",
    }
    repairs = 0
    input_tokens = output_tokens = 0
    first_pass = False
    invalid_output: dict[str, Any] | None = None
    validation_errors: Any | None = None
    try:
        while True:
            result = await _call(
                client,
                system_prompt=prompt if repairs == 0 else f"{prompt}\n\n{REPAIR_INSTRUCTION}",
                user_payload=(
                    payload
                    if repairs == 0
                    else {
                        "original_request": payload,
                        "validation_errors": validation_errors,
                        "invalid_output": invalid_output,
                    }
                ),
                task_id=task["id"],
                prompt_version="v0.4",
                temperature=0.5 if repairs == 0 else 0.2,
            )
            input_tokens += result.input_tokens or 0
            output_tokens += result.output_tokens or 0
            invalid_output = result.parsed_data
            try:
                _validate_generated(invalid_output, trip)
                first_pass = repairs == 0
                break
            except AppError as exc:
                validation_errors = exc.detail
                if repairs >= 2:
                    raise
                repairs += 1
        return EvalResult(
            task["id"],
            "generate",
            True,
            first_pass,
            repairs,
            round((time.perf_counter() - started) * 1000),
            input_tokens,
            output_tokens,
        )
    except Exception as exc:
        code, message, detail = _error_payload(exc)
        return EvalResult(
            task["id"],
            "generate",
            False,
            False,
            repairs,
            round((time.perf_counter() - started) * 1000),
            input_tokens,
            output_tokens,
            code,
            message,
            detail,
        )


async def run_replan(
    client: DeepSeekClient, task: tuple[str, int, str, str], base: dict[str, Any]
) -> EvalResult:
    task_id, day_number, after_time, instruction = task
    started = time.perf_counter()
    prompt = load_shared_prompt("replan-day", "v0.2")
    target_day = deepcopy(base["days"][day_number - 1])
    model_request = {
        "trip_context": {"city": base["city"], "meta": base["meta"], "next_activity_id": "act-9"},
        "target_day": target_day,
        "scope": {"type": "rest_of_day", "day_index": day_number, "after_time": after_time},
        "trigger": {
            "reason_type": "user_request",
            "description": instruction,
            "target_activity_ids": [],
        },
        "user_instruction": instruction,
        "candidate_replacements": [],
    }
    repairs = 0
    input_tokens = output_tokens = 0
    validation_errors: Any | None = None
    invalid_output: dict[str, Any] | None = None
    try:
        while True:
            result = await _call(
                client,
                system_prompt=prompt
                if repairs == 0
                else f"{prompt}\n\n{REPLAN_REPAIR_INSTRUCTION}",
                user_payload=(
                    model_request
                    if repairs == 0
                    else {
                        "original_request": model_request,
                        "validation_errors": validation_errors,
                        "invalid_output": invalid_output,
                    }
                ),
                task_id=task_id,
                prompt_version="v0.2",
                temperature=0.5 if repairs == 0 else 0.2,
            )
            input_tokens += result.input_tokens or 0
            output_tokens += result.output_tokens or 0
            invalid_output = result.parsed_data
            try:
                candidate = _complete_replan_candidate(invalid_output, base, target_day=day_number)
                validate_itinerary(candidate["proposed_itinerary"])
                validate_replan_candidate(
                    base, candidate, day_number=day_number, after_time=after_time
                )
                break
            except AppError as exc:
                validation_errors = exc.detail
                if repairs >= 2:
                    raise
                repairs += 1
        return EvalResult(
            task_id,
            "replan",
            True,
            repairs == 0,
            repairs,
            round((time.perf_counter() - started) * 1000),
            input_tokens,
            output_tokens,
        )
    except Exception as exc:
        code, message, detail = _error_payload(exc)
        return EvalResult(
            task_id,
            "replan",
            False,
            False,
            repairs,
            round((time.perf_counter() - started) * 1000),
            input_tokens,
            output_tokens,
            code,
            message,
            detail,
        )


async def run_revise(
    client: DeepSeekClient, task: tuple[str, dict[str, Any], str], base: dict[str, Any]
) -> EvalResult:
    task_id, changed_constraints, instruction = task
    started = time.perf_counter()
    prompt = load_shared_prompt("revise-itinerary", "v0.2")
    model_request = {
        "itinerary_json": base,
        "changed_constraints": changed_constraints,
        "user_instruction": instruction,
    }
    repairs = 0
    input_tokens = output_tokens = 0
    validation_errors: Any | None = None
    invalid_output: dict[str, Any] | None = None
    try:
        while True:
            result = await _call(
                client,
                system_prompt=prompt
                if repairs == 0
                else f"{prompt}\n\n{REVISION_REPAIR_INSTRUCTION}",
                user_payload=(
                    model_request
                    if repairs == 0
                    else {
                        "original_request": model_request,
                        "validation_errors": validation_errors,
                        "invalid_output": invalid_output,
                    }
                ),
                task_id=task_id,
                prompt_version="v0.2",
                temperature=0.5 if repairs == 0 else 0.2,
            )
            input_tokens += result.input_tokens or 0
            output_tokens += result.output_tokens or 0
            invalid_output = result.parsed_data
            try:
                candidate = _complete_replan_candidate(invalid_output, base)
                validate_itinerary(candidate["proposed_itinerary"])
                validate_revision_candidate(base, candidate)
                break
            except AppError as exc:
                validation_errors = exc.detail
                if repairs >= 2:
                    raise
                repairs += 1
        return EvalResult(
            task_id,
            "revise",
            True,
            repairs == 0,
            repairs,
            round((time.perf_counter() - started) * 1000),
            input_tokens,
            output_tokens,
        )
    except Exception as exc:
        code, message, detail = _error_payload(exc)
        return EvalResult(
            task_id,
            "revise",
            False,
            False,
            repairs,
            round((time.perf_counter() - started) * 1000),
            input_tokens,
            output_tokens,
            code,
            message,
            detail,
        )


def _summary(results: list[EvalResult]) -> dict[str, Any]:
    latencies = [item.latency_ms for item in results]
    succeeded = [item for item in results if item.success]
    return {
        "total": len(results),
        "succeeded": len(succeeded),
        "failed": len(results) - len(succeeded),
        "success_rate": round(len(succeeded) / len(results), 4),
        "first_pass_succeeded": sum(item.first_pass_success for item in results),
        "first_pass_success_rate": round(
            sum(item.first_pass_success for item in results) / len(results), 4
        ),
        "repaired_successes": sum(item.success and item.repair_count > 0 for item in results),
        "median_latency_ms": round(statistics.median(latencies)),
        "mean_latency_ms": round(statistics.mean(latencies)),
        "total_input_tokens": sum(item.input_tokens for item in results),
        "total_output_tokens": sum(item.output_tokens for item in results),
        "by_type": {
            kind: {
                "total": sum(item.task_type == kind for item in results),
                "succeeded": sum(item.task_type == kind and item.success for item in results),
                "first_pass_succeeded": sum(
                    item.task_type == kind and item.first_pass_success for item in results
                ),
            }
            for kind in ("generate", "replan", "revise")
        },
        "failure_codes": {
            code: sum(item.error_code == code for item in results)
            for code in sorted({item.error_code for item in results if item.error_code})
        },
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--live", action="store_true", help="Run against the configured DeepSeek API"
    )
    parser.add_argument("--output", type=Path, default=REPORT_DIR / "report.json")
    args = parser.parse_args()
    if not args.live:
        raise SystemExit("This runner measures real AI behavior. Pass --live to start.")
    settings = get_settings()
    if settings.llm_use_fake or not settings.deepseek_api_key:
        raise SystemExit("Set LLM_USE_FAKE=false and configure DEEPSEEK_API_KEY first.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    results: list[EvalResult] = []
    base = _base_itinerary()
    async with httpx.AsyncClient() as http_client:
        client = DeepSeekClient(
            base_url=settings.deepseek_base_url,
            api_key=settings.deepseek_api_key,
            client=http_client,
        )
        jobs: list[tuple[str, Callable[[], Any]]] = []
        jobs.extend(
            (task["id"], lambda task=task: run_generate(client, task)) for task in GENERATE_TASKS
        )
        jobs.extend(
            (task[0], lambda task=task: run_replan(client, task, base)) for task in REPLAN_TASKS
        )
        jobs.extend(
            (task[0], lambda task=task: run_revise(client, task, base)) for task in REVISE_TASKS
        )
        for index, (task_id, job) in enumerate(jobs, start=1):
            print(f"[{index:02d}/16] {task_id} ...", flush=True)
            item = await job()
            results.append(item)
            status = "PASS" if item.success else f"FAIL {item.error_code}"
            print(
                f"          {status} | first_pass={item.first_pass_success} "
                f"repairs={item.repair_count} latency={item.latency_ms / 1000:.1f}s",
                flush=True,
            )

    report = {
        "mode": "live",
        "model": settings.deepseek_model,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "scope_note": (
            "Measures LLM JSON output plus local Schema/business validation. "
            "It does not persist trips or run AMap/QWeather enrichment."
        ),
        "summary": _summary(results),
        "results": [asdict(item) for item in results],
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2), flush=True)
    print(f"Report: {args.output}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
