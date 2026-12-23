"""Єдиний 4-кроковий розклад пам'яті слова (спільний для карток і вправ)."""

from __future__ import annotations

DAY_MINUTES = 24 * 60
STAGE_INTERVALS = {
    0: 0,
    1: DAY_MINUTES,
    2: 3 * DAY_MINUTES,
    3: 7 * DAY_MINUTES,
    4: 14 * DAY_MINUTES,
}
MAX_MASTERED_INTERVAL = 60 * DAY_MINUTES

# Групи глибини володіння словом (1 — впізнавання, 4 — активне мовлення)
STAGE_GROUP_EXERCISES = {
    1: {"triple_context", "audio_zoom"},
    2: {"cloze_grammar", "cloze_audio", "cloze_collocation", "minimal_pairs"},
    3: {"order_full", "order_clause", "vanishing", "context_remix"},
    4: {"skeleton", "mini_dialogue"},
}
EXERCISE_GROUPS = {
    ex: group for group, names in STAGE_GROUP_EXERCISES.items() for ex in names
}
EXERCISE_GROUPS.update({"story_pack": 2, "synonyms_nuance": 2})


def exercise_group(exercise_type: str) -> int:
    return int(EXERCISE_GROUPS.get(exercise_type, 2))


def direction_group(direction: str) -> int:
    return 4 if direction == "uk_to_de" else 1


def interval_label(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} хв"
    days = max(1, round(minutes / DAY_MINUTES))
    if days == 1:
        return "1 день"
    if 2 <= days <= 4:
        return f"{days} дні"
    return f"{days} днів"


def next_review_label(minutes: int) -> str:
    return f"Наступний повтор: через {interval_label(minutes)}"


def review_good_interval(stage: int, current_interval: int = 0, just_advanced: bool = False) -> int:
    if stage <= 0:
        return STAGE_INTERVALS[1]
    if stage < 4:
        return STAGE_INTERVALS[stage]
    if just_advanced:
        return STAGE_INTERVALS[4]
    if current_interval >= 60 * DAY_MINUTES:
        return MAX_MASTERED_INTERVAL
    if current_interval >= 30 * DAY_MINUTES:
        return 60 * DAY_MINUTES
    if current_interval >= 14 * DAY_MINUTES:
        return 30 * DAY_MINUTES
    return 14 * DAY_MINUTES


def hard_interval(stage: int) -> int:
    return 3 * DAY_MINUTES if stage >= 4 else DAY_MINUTES


def step_after_success(
    current_stage: int,
    current_interval: int,
    last_advance_day: str,
    activity_group: int,
    today: str,
    *,
    has_active_error: bool = False,
) -> tuple[int, int, bool, str]:
    """Повертає (new_stage, interval_minutes, advanced, new_last_advance_day).

    Не більше +1 кроку за календарний день; для переходу на крок N+1 потрібна
    чиста відповідь групи N+1 або вищої.
    """
    stage = max(0, min(4, int(current_stage or 0)))
    advanced = False
    new_day = last_advance_day or ""
    required_group = min(4, stage + 1)
    if stage < 4 and last_advance_day != today and activity_group >= required_group:
        if not (stage + 1 >= 4 and has_active_error):
            stage += 1
            advanced = True
            new_day = today
    if advanced:
        interval = STAGE_INTERVALS[stage]
    else:
        interval = review_good_interval(stage, int(current_interval or 0), False)
    return stage, interval, advanced, new_day


def step_back_on_error(current_stage: int) -> int:
    stage = max(0, min(4, int(current_stage or 0)))
    return stage - 1 if stage >= 2 else stage
