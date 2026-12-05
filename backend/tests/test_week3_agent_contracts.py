from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.agent_contracts.business_validation import (
    lunch_requirement_errors,
    validate_replan_candidate,
    validate_revision_candidate,
)
from app.agent_contracts.loader import load_shared_prompt, validate_itinerary
from app.core.errors import AppError
from app.services.ai_service import (
    _apply_changed_constraints_to_trip,
    _collect_revision_days,
    _complete_replan_candidate,
    _normalize_generated_itinerary,
    _only_collaboration_revisions,
    _rebase_replan_candidate,
    _repair_opening_hours_order,
    _validate_initial_generation_content,
    _validate_replan_feasibility,
)


def test_opening_hours_repair_moves_limited_activity_before_meal() -> None:
    draft = {
        "days": [
            {
                "activities": [
                    {"activity_id": "act-1", "type": "poi", "title": "沙滩"},
                    {"activity_id": "act-2", "type": "meal", "title": "午餐"},
                    {"activity_id": "act-3", "type": "poi", "title": "17点闭园的步道"},
                ]
            },
            {"activities": [{"activity_id": "act-4", "type": "poi", "title": "古城"}]},
        ]
    }
    errors = [
        {
            "code": "OPEN_HOURS_NO_FIT",
            "path": "days.1.activities.2",
            "message": "无法在营业时段内安排",
        }
    ]

    repaired = _repair_opening_hours_order(draft, errors)

    assert repaired is not None
    assert [item["title"] for item in repaired["days"][0]["activities"]] == [
        "沙滩",
        "17点闭园的步道",
        "午餐",
    ]
    assert [
        item["activity_id"] for day in repaired["days"] for item in day["activities"]
    ] == ["act-1", "act-2", "act-3", "act-4"]
    assert [item["title"] for item in draft["days"][0]["activities"]] == [
        "沙滩",
        "午餐",
        "17点闭园的步道",
    ]


def _itinerary() -> dict:
    return {
        "schema_version": "1.1",
        "trip_id": "00000000-0000-0000-0000-000000000001",
        "version": 2,
        "city": {"name": "成都"},
        "meta": {
            "title": "测试行程",
            "date_start": "2026-10-31",
            "date_end": "2026-10-31",
            "traveler_count": 2,
            "budget_total": {
                "amount": 1000,
                "currency": "CNY",
                "price_type": "estimate",
                "source": "manual",
            },
        },
        "days": [
            {
                "date": "2026-10-31",
                "day_index": 1,
                "activities": [
                    {
                        "activity_id": "act-1",
                        "type": "poi",
                        "title": "人民公园",
                        "time_slot": {"start": "09:00", "end": "11:00"},
                        "location": {"name": "人民公园"},
                        "cost": {
                            "amount": 0,
                            "currency": "CNY",
                            "price_type": "estimate",
                            "source": "llm",
                        },
                        "status": "planned",
                    }
                ],
                "transfers": [],
            }
        ],
        "cost_summary": {
            "total_estimate": {
                "amount": 0,
                "currency": "CNY",
                "price_type": "estimate",
                "source": "manual",
            }
        },
        "members": [],
        "permissions": {"collab_mode": "A2_poll"},
        "revisions": [],
        "candidates": [],
    }


def test_shared_replan_prompt_is_loaded_from_tech_one_document() -> None:
    generation_prompt = load_shared_prompt("itinerary-generation", "v0.4")
    prompt = load_shared_prompt("replan-day", "v0.2")
    assert "地点选择规划器" in generation_prompt
    assert "不输出 time_slot" in generation_prompt
    assert "重排模块" in prompt
    assert "activity_id" in prompt


def test_replan_candidate_passes_schema_and_business_validation() -> None:
    original = _itinerary()
    proposed = deepcopy(original)
    proposed["days"][0]["activities"][0]["time_slot"] = {
        "start": "10:00",
        "end": "12:00",
    }
    candidate = {
        "summary": "把人民公园改到十点",
        "diff": {
            "ops": [
                {
                    "op": "replace",
                    "activity_id": "act-1",
                    "day_index": 1,
                    "fields": ["time_slot"],
                    "reason": "用户要求",
                }
            ]
        },
        "proposed_itinerary": proposed,
    }

    completed = _complete_replan_candidate(candidate, original)
    validate_itinerary(completed["proposed_itinerary"])
    validate_replan_candidate(
        original,
        completed,
        day_number=1,
        after_time="09:00",
    )


def test_replan_candidate_rejects_cross_day_diff() -> None:
    original = _itinerary()
    candidate = {
        "summary": "错误越界",
        "diff": {
            "ops": [
                {
                    "op": "replace",
                    "activity_id": "act-1",
                    "day_index": 2,
                    "fields": ["time_slot"],
                }
            ]
        },
        "proposed_itinerary": deepcopy(original),
    }

    with pytest.raises(AppError) as exc_info:
        validate_replan_candidate(original, candidate, day_number=1, after_time="09:00")
    assert exc_info.value.code == "AGENT_OUTPUT_INVALID"
    assert exc_info.value.detail[0]["code"] == "OP_OUTSIDE_SCOPE_DAY"


def test_replan_rejects_new_opening_hours_conflict() -> None:
    original = _itinerary()
    original["days"][0]["activities"] = [
        {
            "activity_id": "act-1",
            "type": "poi",
            "title": "演唱会",
            "time_slot": {"start": "18:45", "end": "20:00"},
            "location": {"name": "体育中心"},
            "status": "planned",
        },
        {
            "activity_id": "act-2",
            "type": "meal",
            "title": "晚餐",
            "time_slot": {"start": "20:05", "end": "20:25"},
            "location": {"name": "十少茶餐室"},
            "open_hours_hint": "10:00-20:30",
            "status": "planned",
        },
    ]
    proposed = deepcopy(original)
    proposed["days"][0]["activities"][0]["time_slot"] = {
        "start": "18:45",
        "end": "22:00",
    }
    proposed["days"][0]["activities"][1]["time_slot"] = {
        "start": "22:20",
        "end": "23:20",
    }

    with pytest.raises(AppError) as exc_info:
        _validate_replan_feasibility(original, proposed)

    assert exc_info.value.code == "AGENT_OUTPUT_INVALID"
    assert exc_info.value.detail[0]["code"] == "OUTSIDE_OPEN_HOURS"


def test_scoped_replan_day_is_merged_into_full_itinerary() -> None:
    original = _itinerary()
    original["days"].append(
        {"date": "2026-10-21", "day_index": 2, "theme": "第二天", "activities": []}
    )
    proposed_day = deepcopy(original["days"][0])
    proposed_day["theme"] = "调整后的第一天"

    completed = _complete_replan_candidate(
        {"summary": "调整第一天", "diff": {"ops": []}, "proposed_day": proposed_day},
        original,
        target_day=1,
    )

    assert completed["proposed_itinerary"]["days"][0]["theme"] == "调整后的第一天"
    assert completed["proposed_itinerary"]["days"][1] == original["days"][1]
    assert "proposed_day" not in completed


def test_revision_candidate_preserves_activity_ids() -> None:
    original = _itinerary()
    candidate = {
        "summary": "不需要修改",
        "diff": {"ops": []},
        "proposed_itinerary": deepcopy(original),
    }
    validate_revision_candidate(original, candidate)


def test_revision_days_allow_rebase_only_for_different_day() -> None:
    revisions = [
        SimpleNamespace(resource_type="member", diff_content={}),
        SimpleNamespace(
            resource_type="activity",
            diff_content={"before": {"day_number": 2}, "after": {"day_number": 2}},
        ),
    ]
    assert _collect_revision_days(revisions) == {2}  # type: ignore[arg-type]

    unknown = [SimpleNamespace(resource_type="activity", diff_content={"source": "legacy"})]
    assert _collect_revision_days(unknown) is None  # type: ignore[arg-type]


def test_collaboration_revisions_do_not_invalidate_itinerary_candidate() -> None:
    collaboration_only = [
        SimpleNamespace(resource_type="member", diff_content={"after": {"role": "editor"}}),
        SimpleNamespace(
            resource_type="trip",
            diff_content={"share_code": "regenerated", "expires_at": "2026-11-18"},
        ),
    ]
    assert _only_collaboration_revisions(collaboration_only)  # type: ignore[arg-type]

    itinerary_changed = [
        *collaboration_only,
        SimpleNamespace(resource_type="activity", diff_content={"day_number": 1}),
    ]
    assert not _only_collaboration_revisions(itinerary_changed)  # type: ignore[arg-type]

    core_trip_changed = [
        SimpleNamespace(resource_type="trip", diff_content={"after": {"end_date": "2026-12-03"}})
    ]
    assert not _only_collaboration_revisions(core_trip_changed)  # type: ignore[arg-type]


def test_replan_candidate_rebases_target_day_onto_latest_snapshot() -> None:
    current = _itinerary()
    current["days"].append(
        {
            "date": "2026-11-01",
            "day_index": 2,
            "activities": [],
            "transfers": [],
        }
    )
    proposed = deepcopy(current)
    proposed["days"][0]["activities"][0]["title"] = "成都博物馆"
    candidate = {
        "summary": "改为室内活动",
        "diff": {"ops": []},
        "proposed_itinerary": proposed,
    }
    latest = deepcopy(current)
    latest["days"][1]["theme"] = "队友刚更新的第二天"

    rebased = _rebase_replan_candidate(candidate, latest, 1)

    assert rebased["proposed_itinerary"]["days"][0]["activities"][0]["title"] == "成都博物馆"
    assert rebased["proposed_itinerary"]["days"][1]["theme"] == "队友刚更新的第二天"


def test_revision_updates_stable_trip_business_fields() -> None:
    trip = SimpleNamespace(
        total_budget=2000,
        traveler_count=2,
        preferences={},
        constraints={"pace": "normal"},
    )
    _apply_changed_constraints_to_trip(
        trip,  # type: ignore[arg-type]
        {
            "updated": {
                "budget_total": {"amount": 1500},
                "traveler_count": 3,
                "preferences": ["美食"],
                "pace": "relaxed",
            }
        },
    )
    assert trip.total_budget == 1500
    assert trip.traveler_count == 3
    assert trip.preferences == {"items": ["美食"]}
    assert trip.constraints["pace"] == "relaxed"


def test_generation_normalizes_common_deepseek_aliases() -> None:
    normalized = _normalize_generated_itinerary(
        {
            "days": [
                {
                    "date": "2026-11-05",
                    "activities": [
                        {
                            "name": "成都博物馆",
                            "type": "attraction",
                            "time": "09:00-11:00",
                            "location": "成都博物馆",
                            "cost": 0,
                        },
                        {
                            "name": "午餐",
                            "type": "restaurant",
                            "start_time": "12:00",
                            "end_time": "13:00",
                            "location": {"address": "春熙路"},
                            "cost": 60,
                        },
                    ],
                }
            ],
            "cost_summary": {"total_estimate": 60},
        }
    )
    first, second = normalized["days"][0]["activities"]
    assert first["activity_id"] == "act-1"
    assert first["title"] == "成都博物馆"
    assert first["type"] == "poi"
    assert first["time_slot"] == {"start": "09:00", "end": "11:00"}
    assert first["cost"]["amount"] == 0
    assert second["activity_id"] == "act-2"
    assert second["type"] == "meal"
    assert second["location"]["name"] == "午餐"
    assert normalized["cost_summary"]["total_estimate"]["amount"] == 60


def test_initial_generation_rejects_empty_days() -> None:
    with pytest.raises(AppError) as exc_info:
        _validate_initial_generation_content(
            {"days": [{"day_index": 1, "activities": []}]}
        )
    assert exc_info.value.code == "AGENT_OUTPUT_INVALID"
    assert exc_info.value.detail[0]["code"] == "EMPTY_GENERATED_DAY"


def test_initial_generation_rejects_missing_lunch_on_midday_day() -> None:
    with pytest.raises(AppError) as exc_info:
        _validate_initial_generation_content(
            {
                "days": [
                    {
                        "day_index": 1,
                        "activities": [
                            {
                                "type": "poi",
                                "title": "上午参观",
                                "time_slot": {"start": "09:00", "end": "12:00"},
                                "location": {"name": "博物馆"},
                            },
                            {
                                "type": "poi",
                                "title": "下午游览",
                                "time_slot": {"start": "13:30", "end": "16:00"},
                                "location": {"name": "老街"},
                            },
                        ],
                    }
                ]
            }
        )
    assert any(item["code"] == "MISSING_LUNCH" for item in exc_info.value.detail)


def test_all_day_park_visit_may_omit_separate_lunch() -> None:
    itinerary = {
        "days": [
            {
                "day_index": 1,
                "activities": [
                    {
                        "type": "poi",
                        "title": "长隆野生动物世界全天游玩",
                        "time_slot": {"start": "09:00", "end": "15:00"},
                        "location": {"name": "长隆野生动物世界"},
                    }
                ],
            }
        ]
    }
    assert lunch_requirement_errors(itinerary) == []


def test_regular_lunch_satisfies_midday_requirement() -> None:
    itinerary = {
        "days": [
            {
                "day_index": 1,
                "activities": [
                    {
                        "type": "poi",
                        "title": "上午参观",
                        "time_slot": {"start": "09:00", "end": "11:30"},
                    },
                    {
                        "type": "meal",
                        "title": "午餐",
                        "time_slot": {"start": "12:00", "end": "13:00"},
                    },
                    {
                        "type": "poi",
                        "title": "下午参观",
                        "time_slot": {"start": "13:30", "end": "16:00"},
                    },
                ],
            }
        ]
    }
    assert lunch_requirement_errors(itinerary) == []


def test_explicit_late_lunch_is_not_rejected() -> None:
    itinerary = {
        "days": [
            {
                "day_index": 1,
                "activities": [
                    {
                        "type": "poi",
                        "title": "玉龙雪山游览",
                        "time_slot": {"start": "09:00", "end": "15:00"},
                    },
                    {
                        "type": "meal",
                        "title": "雪厨自助餐厅午餐",
                        "time_slot": {"start": "15:30", "end": "16:30"},
                    },
                ],
            }
        ]
    }
    assert lunch_requirement_errors(itinerary) == []


def test_replan_replaced_lunch_still_counts_as_current_lunch() -> None:
    itinerary = {
        "days": [
            {
                "day_index": 2,
                "activities": [
                    {
                        "type": "poi",
                        "title": "玉龙雪山游览",
                        "status": "planned",
                        "time_slot": {"start": "09:00", "end": "14:00"},
                    },
                    {
                        "type": "meal",
                        "title": "午餐：雪山脚下纳西风味餐厅",
                        "status": "replaced",
                        "time_slot": {"start": "14:30", "end": "15:30"},
                    },
                ],
            }
        ]
    }
    assert lunch_requirement_errors(itinerary) == []
