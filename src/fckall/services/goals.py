# -*- coding: utf-8 -*-
"""Доменный сервис целей (правило <= 2 активных целей ранга A)."""

from fckall.core import models
from fckall.services.constants import RANKS
from fckall.services.errors import ConflictError, NotFoundError, ValidationError


def list_goals():
    rows = models.query(
        "SELECT * FROM goals ORDER BY "
        "CASE rank WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END, id"
    )
    active_a = models.query_one(
        "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1"
    )["c"]
    return {"goals": rows, "active_a": active_a}


def list_goal_choices():
    """Короткий список целей (id, goal) для выпадающих списков."""
    return models.query("SELECT id, goal FROM goals ORDER BY id")


def create_goal(
    goal,
    rank="C",
    *,
    result="",
    deadline="",
    serves="",
    process="",
    norm="",
    minimum="",
    trigger="",
    weekly_metric="",
):
    name = (goal or "").strip()
    if not name or rank not in RANKS:
        raise ValidationError("Укажите название цели и допустимый ранг A, B или C.")
    with models.transaction() as conn:
        if rank == "A":
            active_a = conn.execute(
                "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1"
            ).fetchone()["c"]
            if active_a >= 2:
                raise ConflictError("Нельзя иметь больше двух активных целей ранга A.")
        cur = conn.execute(
            "INSERT INTO goals (goal, result, deadline, serves, process, norm, "
            "minimum, trigger, weekly_metric, rank) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                result or "",
                deadline or "",
                serves or "",
                process or "",
                norm or "",
                minimum or "",
                trigger or "",
                weekly_metric or "",
                rank,
            ),
        )
        return cur.lastrowid


def update_goal(goal_id, **fields):
    with models.transaction() as conn:
        goal = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
        if not goal:
            raise NotFoundError("Цель не найдена.")
        rank = fields.get("rank", goal["rank"])
        name = (fields.get("goal", goal["goal"]) or "").strip()
        if not name or rank not in RANKS:
            raise ValidationError("Укажите название цели и допустимый ранг A, B или C.")
        if goal["active"] and rank == "A" and goal["rank"] != "A":
            active_a = conn.execute(
                "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1"
            ).fetchone()["c"]
            if active_a >= 2:
                raise ConflictError("Нельзя иметь больше двух активных целей ранга A.")
        conn.execute(
            "UPDATE goals SET goal=?, result=?, deadline=?, serves=?, process=?, "
            "norm=?, minimum=?, trigger=?, weekly_metric=?, rank=? WHERE id=?",
            (
                name,
                fields.get("result", goal["result"]),
                fields.get("deadline", goal["deadline"]),
                fields.get("serves", goal["serves"]),
                fields.get("process", goal["process"]),
                fields.get("norm", goal["norm"]),
                fields.get("minimum", goal["minimum"]),
                fields.get("trigger", goal["trigger"]),
                fields.get("weekly_metric", goal["weekly_metric"]),
                rank,
                goal_id,
            ),
        )


def toggle_goal(goal_id):
    """Переключает активность цели. Возвращает новое значение active (0/1) или None."""
    with models.transaction() as conn:
        goal = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
        if not goal:
            return None
        new_active = 0 if goal["active"] else 1
        if new_active and goal["rank"] == "A":
            active_a = conn.execute(
                "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1 "
                "AND id != ?",
                (goal_id,),
            ).fetchone()["c"]
            if active_a >= 2:
                raise ConflictError("Нельзя иметь больше двух активных целей ранга A.")
        conn.execute("UPDATE goals SET active = ? WHERE id = ?", (new_active, goal_id))
        return new_active


def delete_goal(goal_id):
    with models.transaction() as conn:
        conn.execute("UPDATE habits SET goal_id = NULL WHERE goal_id = ?", (goal_id,))
        conn.execute("UPDATE calendar_blocks SET goal_id = NULL WHERE goal_id = ?", (goal_id,))
        conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
