# -*- coding: utf-8 -*-
"""Доменный сервис планирования: планы «если — то», стартовый ритуал, план внедрения."""

from fckall.core import models
from fckall.services.constants import IMPLEMENTATION_PHASES
from fckall.services.errors import ValidationError


# ---------------------------------------------------------------------------
# Планы «если — то»
# ---------------------------------------------------------------------------
def get_if_then_state():
    plans = models.query(
        "SELECT p.*, h.name AS habit_name FROM if_then_plans p "
        "LEFT JOIN habits h ON h.id = p.habit_id ORDER BY p.id"
    )
    habits = models.query("SELECT id, name FROM habits ORDER BY id")
    return {"plans": plans, "habits": habits}


def create_if_then_plan(condition, action, habit_id=None):
    cond = (condition or "").strip()
    act = (action or "").strip()
    if not cond or not act:
        raise ValidationError("Заполните оба поля: «если» и «то».")
    with models.transaction() as conn:
        resolved_habit = None
        if habit_id not in (None, ""):
            try:
                hid = int(habit_id)
            except (TypeError, ValueError):
                hid = None
            if hid is not None and conn.execute(
                "SELECT 1 FROM habits WHERE id = ?", (hid,)
            ).fetchone():
                resolved_habit = hid
        cur = conn.execute(
            "INSERT INTO if_then_plans (condition, action, habit_id) VALUES (?, ?, ?)",
            (cond, act, resolved_habit),
        )
        return cur.lastrowid


def delete_if_then_plan(plan_id):
    models.execute("DELETE FROM if_then_plans WHERE id = ?", (plan_id,))


# ---------------------------------------------------------------------------
# Стартовый ритуал
# ---------------------------------------------------------------------------
def get_ritual_state():
    blocks = models.query("SELECT DISTINCT block FROM ritual_steps ORDER BY block")
    steps = models.query("SELECT * FROM ritual_steps ORDER BY block, step_order")
    grouped = {}
    for b in blocks:
        grouped[b["block"]] = [s for s in steps if s["block"] == b["block"]]
    return {"grouped": grouped, "steps": steps}


def create_ritual_step(block, text, step_type="physical"):
    clean_block = (block or "").strip()
    clean_text = (text or "").strip()
    if not clean_block or not clean_text:
        raise ValidationError("Укажите блок и текст шага ритуала.")
    stype = step_type if step_type in ("physical", "mechanics") else "physical"
    with models.transaction() as conn:
        row = conn.execute(
            "SELECT MAX(step_order) AS m FROM ritual_steps WHERE block = ?",
            (clean_block,),
        ).fetchone()
        max_order = (row["m"] if row else 0) or 0
        cur = conn.execute(
            "INSERT INTO ritual_steps (block, step_order, step_type, text) "
            "VALUES (?, ?, ?, ?)",
            (clean_block, max_order + 1, stype, clean_text),
        )
        return cur.lastrowid


def delete_ritual_step(step_id):
    models.execute("DELETE FROM ritual_steps WHERE id = ?", (step_id,))


# ---------------------------------------------------------------------------
# План внедрения
# ---------------------------------------------------------------------------
def get_implementation_state():
    phase = models.get_setting("implementation_phase", "0")
    progress = {
        r["task_key"]: r["done"]
        for r in models.query("SELECT * FROM implementation_progress")
    }
    return {
        "phases": IMPLEMENTATION_PHASES,
        "current_phase": phase,
        "progress": progress,
    }


def set_implementation_phase(phase):
    val = str(phase)
    if val not in ("0", "1", "2", "3"):
        raise ValidationError("Допустимые фазы внедрения: 0, 1, 2, 3.")
    models.set_setting("implementation_phase", val)
    return val


def set_implementation_task(task_key, done):
    valid_keys = {k for p in IMPLEMENTATION_PHASES for k, _ in p["tasks"]}
    key = (task_key or "").strip()
    if key not in valid_keys:
        raise ValidationError("Неизвестный ключ задачи внедрения.")
    flag = 1 if done else 0
    models.execute(
        "INSERT INTO implementation_progress (task_key, done) VALUES (?, ?) "
        "ON CONFLICT(task_key) DO UPDATE SET done=excluded.done",
        (key, flag),
    )
    return flag
