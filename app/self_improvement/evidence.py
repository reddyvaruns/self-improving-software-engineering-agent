"""Conservative recurrence checks that count independent tasks, not retries."""

from collections import defaultdict
from typing import Iterable


def recurring_patterns(incidents: Iterable[dict], *, minimum_tasks: int = 2) -> list[dict]:
    grouped: dict[tuple[str, str], set[str]] = defaultdict(set)
    for item in incidents:
        task_id = str(item.get("task_id", ""))
        category = str(item.get("category", ""))
        user_id = str(item.get("user_id", ""))
        if task_id and category and user_id:
            grouped[(user_id, category)].add(task_id)
    return [{"user_id": user_id, "category": category, "independent_task_count": len(tasks),
             "eligible_for_review": len(tasks) >= minimum_tasks}
            for (user_id, category), tasks in sorted(grouped.items())]
