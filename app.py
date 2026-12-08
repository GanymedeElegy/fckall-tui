# -*- coding: utf-8 -*-
"""Веб-приложение «Супер-дисциплина».

Локальный журнал по «Методичке дисциплина (v2).txt».
Интернет нужен только для обновления подключённого Google Calendar.

Запуск: двойной клик по run.command (или `python app.py`).
"""

import io
import secrets
import sys
import webbrowser
from datetime import date, datetime, time, timedelta
from threading import Event, Thread

import openpyxl
from flask import (
    Flask,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from markupsafe import Markup
from werkzeug.serving import make_server

import agenda
import excel_import
import google_calendar
import models

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)
app.config.update(TRUSTED_HOSTS=['localhost', '127.0.0.1'], SESSION_COOKIE_SAMESITE='Lax')


@app.after_request
def local_response(response):
    response.headers['Referrer-Policy'] = 'no-referrer'
    if request.endpoint != 'static':
        response.headers['Cache-Control'] = 'no-store'
    return response


# ---------------------------------------------------------------------------
# Защита форм: токен сессии (CSRF)
# ---------------------------------------------------------------------------
# SameSite=Lax отсекает чужие POST из большинства браузеров, но не все (и не
# старое ПО). Поэтому каждая изменяющая запрос форма несёт токен сессии:
# без него запрос отклоняется до выполнения маршрута.
CSRF_FIELD = 'csrf_token'
CSRF_HEADER = 'X-CSRF-Token'
CSRF_SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS', 'TRACE')


def csrf_token():
    """Токен текущей сессии: создаётся один раз и живёт до перезапуска журнала."""
    token = session.get(CSRF_FIELD)
    if not token:
        token = session[CSRF_FIELD] = secrets.token_urlsafe(32)
    return token


def csrf_field():
    """Скрытое поле для форм — браузер отправит его вместе с остальными данными."""
    return Markup(f'<input type="hidden" name="{CSRF_FIELD}" value="{csrf_token()}">')


def csrf_valid():
    """Сверяет токен из формы или заголовка X-CSRF-Token с токеном сессии."""
    expected = session.get(CSRF_FIELD, '')
    provided = request.form.get(CSRF_FIELD) or request.headers.get(CSRF_HEADER, '')
    return bool(expected) and secrets.compare_digest(expected.encode(), provided.encode())


@app.before_request
def verify_csrf():
    csrf_token()  # токен готов до того, как отрендерится первая форма
    if request.method in CSRF_SAFE_METHODS:
        return None
    if not csrf_valid():
        abort(403, description='Форма устарела или пришла с другой страницы. '
                               'Обновите страницу и повторите действие.')
    return None


# ---------------------------------------------------------------------------
# Справочники (статическая часть методички)
# ---------------------------------------------------------------------------
WEEKDAYS = [
    "Понедельник", "Вторник", "Среда", "Четверг",
    "Пятница", "Суббота", "Воскресенье",
]
WEEKDAYS_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря"]

RANKS = ["A", "B", "C"]
RANK_LABELS = {"A": "A — приоритет", "B": "B — минимальная доза", "C": "C — пауза"}
PRIORITY_COLORS = {"A": "#e74c3c", "B": "#f39c12", "C": "#2ecc71"}

# Причины пропусков и соответствующие правки (раздел 6 методички).
SKIP_REASONS = [
    "Не начал",
    "Начал и бросил",
    "Нет сил",
    "Забыл / другие дела",
    "Не хочу именно это",
]
SKIP_CORRECTIONS = {
    "Не начал": "Усилить стартовый ритуал, проверить триггер и слот",
    "Начал и бросил": "Норма завышена, снизить",
    "Нет сил": "Проверить сон, питание, время слота; сдвинуть в окно энергии",
    "Забыл / другие дела": "Блок в календаре, напоминание, меньше целей",
    "Не хочу именно это": "Пересмотреть задачу или цель на месячном пересмотре",
}

# Признаки навязчивости (раздел 7 методички).
OBSESSIVENESS_QUESTIONS = [
    "Вина или тревога при пропуске",
    "Продолжаешь заниматься при боли или болезни",
    "Оцениваешь день целиком по результату",
    "В плохие периоды пропадает интерес к процессу",
    "Цель вытесняет остальные сферы жизни",
]

# План внедрения (раздел 9 методички).
IMPLEMENTATION_PHASES = [
    {
        "phase": "0",
        "title": "Фаза 0. Подготовка (3 дня)",
        "tasks": [
            ("p0_1", "День 1: цели, ранжирование, шаблоны (раздел 3)"),
            ("p0_2", "День 2: норма и минимум, триггеры, календарь; старт энерго-аудита"),
            ("p0_3", "День 3: трекер, адресат отчёта, подготовка среды без отвлечений; договорённость с тренером и врачом"),
        ],
        "criterion": "Готово, когда все три дня выполнены.",
    },
    {
        "phase": "1",
        "title": "Фаза 1. Возврат (недели 1–2)",
        "tasks": [
            ("p1_1", "Выполняются только норма и минимум, нагрузка не растёт"),
            ("p1_2", "Каждый пропуск закрывается возвратом за ≤24 часа"),
        ],
        "criterion": "Переход дальше: ≥80% выполнения и не больше одного пропуска подряд. Иначе снизить норму и остаться в фазе.",
    },
    {
        "phase": "2",
        "title": "Фаза 2. Закрепление (недели 3–8)",
        "tasks": [
            ("p2_1", "Расписание корректируется по данным энерго-аудита"),
            ("p2_2", "Нагрузка растёт небольшим шагом после 3–4 недель с выполнением ≥80%"),
            ("p2_3", "Вспоминание и Anki — ежедневная привычка"),
            ("p2_4", "Новые привычки не вводятся до конца фазы"),
        ],
        "criterion": "Переход дальше после устойчивых 3–4 недель с выполнением ≥80%.",
    },
    {
        "phase": "3",
        "title": "Фаза 3. Устойчивость (неделя 9 и дальше)",
        "tasks": [
            ("p3_1", "Ежемесячный пересмотр: цели, ранжирование, нормы, защитный контур"),
            ("p3_2", "Одна цель из B или C добавляется только при стабильных A"),
        ],
        "criterion": "Постоянный режим с ежемесячным пересмотром.",
    },
]


# ---------------------------------------------------------------------------
# Контекст шаблонов
# ---------------------------------------------------------------------------
@app.context_processor
def inject_globals():
    return {
        "theme": models.get_setting("theme", "dark"),
        "get_setting": models.get_setting,
        "today": models.today_str(),
        "weekdays": WEEKDAYS,
        "weekdays_short": WEEKDAYS_SHORT,
        "ranks": RANKS,
        "rank_labels": RANK_LABELS,
        "priority_colors": PRIORITY_COLORS,
        "skip_reasons": SKIP_REASONS,
        "skip_corrections": SKIP_CORRECTIONS,
        "get_goals": get_goals,
        "csrf_token": csrf_token(),
        "csrf_field": csrf_field,
    }


def get_goals():
    """Список целей (id, goal) для выпадающих списков в шаблонах."""
    return models.query("SELECT id, goal FROM goals ORDER BY id")


def week_params():
    """Возвращает week_start из query-параметра или текущую неделю."""
    try:
        return validated_week(request.args.get("week") or models.today_str())
    except ValueError:
        return models.week_start()


def validated_week(value):
    day = date.fromisoformat(value)
    if not date(1, 1, 15) <= day <= date(9999, 12, 15):
        raise ValueError("Дата вне допустимого диапазона.")
    return models.week_start(day.isoformat())


# ---------------------------------------------------------------------------
# Главная: журнал дня и критерии недели
# ---------------------------------------------------------------------------
def week_label(monday):
    return f'{monday:%d.%m} — {monday + timedelta(days=6):%d.%m.%Y}'


@app.route("/")
def dashboard():
    day = date.today()
    day_key = day.isoformat()
    ws = week_params()
    stats = models.habit_stats(ws)
    week_total = sum(s['total'] for s in stats)
    week_done = sum(s['done'] for s in stats)
    returns, pending, estimated = models.return_times(ws)
    criteria = {
        'total': week_total, 'done': week_done,
        'percent': round(100 * week_done / week_total, 1) if week_total else None,
        'percent_ok': week_total > 0 and week_done * 100 >= week_total * 80,
        'max_miss': max(s['max_streak_miss'] for s in stats) if week_total else None,
        'max_return': max(returns, default=None), 'return_pending': pending,
        'return_estimated': estimated,
        'signals': models.check_stop_signals(),
    }
    habits = models.query(
        'SELECT h.name, m.mark FROM habits h LEFT JOIN habit_marks m '
        'ON m.habit_id = h.id AND m.date = ? WHERE h.active = 1 ORDER BY h.id', (day_key,),
    )
    habit_done = sum(h['mark'] == 1 for h in habits)
    habit_missed = sum(h['mark'] == 0 for h in habits)
    latest = models.query_one('SELECT * FROM recovery_markers WHERE date <= ? ORDER BY date DESC LIMIT 1', (day_key,))
    fresh_marker = models.query_one(
        'SELECT 1 FROM recovery_markers WHERE date BETWEEN ? AND ? '
        'AND (sleep_hours IS NOT NULL OR resting_pulse IS NOT NULL) LIMIT 1',
        ((day - timedelta(days=1)).isoformat(), day_key),
    )
    active_goals = models.query('SELECT goal, minimum, rank FROM goals WHERE active = 1 ORDER BY id')
    priorities = [g for g in active_goals if g['rank'] == 'A']
    blocks = agenda.local_blocks()
    starter_steps = [
        ('Выберите одну цель', 'Запишите минимум на трудный день.', url_for('goals'), bool(active_goals)),
        ('Поставьте блок', 'Назначьте время и место.', url_for('calendar', _anchor='local-blocks'), bool(blocks)),
        ('Добавьте привычку', 'Поставьте первую отметку после действия.', url_for('tracker'), bool(habits)),
    ]
    phase = models.get_setting('implementation_phase', '0')
    phase_info = next((p for p in IMPLEMENTATION_PHASES if p['phase'] == phase), IMPLEMENTATION_PHASES[0])
    return render_template(
        'dashboard.html', criteria=criteria, stats=stats, week_start=ws,
        week_range=week_label(date.fromisoformat(ws)), day_key=day_key,
        date_label=f'{WEEKDAYS[day.weekday()]} · {day.day} {MONTHS[day.month - 1]} {day.year}',
        schedule=agenda.make_agenda(day, 1, blocks), phase=phase_info,
        starter_steps=starter_steps if not all(step[3] for step in starter_steps) else [],
        habits=habits, habit_done=habit_done, habit_missed=habit_missed,
        habit_open=len(habits) - habit_done - habit_missed,
        latest=latest, fresh_marker=fresh_marker, priorities=priorities,
        today_report=models.query_one('SELECT mark FROM reports WHERE date = ?', (day_key,)),
        reminders=skip_reminders(recent_only=True),
    )


@app.route('/guide')
def guide():
    return render_template(
        'guide.html', phases=IMPLEMENTATION_PHASES,
        refresh_minutes=google_calendar.REFRESH_MINUTES,
        past_days=google_calendar.PAST_DAYS, future_days=google_calendar.FUTURE_DAYS,
    )


# ---------------------------------------------------------------------------
# 1. Цели
# ---------------------------------------------------------------------------
@app.route("/goals")
def goals():
    rows = models.query(
        "SELECT * FROM goals ORDER BY "
        "CASE rank WHEN 'A' THEN 0 WHEN 'B' THEN 1 ELSE 2 END, id"
    )
    active_a = models.query_one(
        "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1"
    )["c"]
    return render_template("goals.html", goals=rows, active_a=active_a)


@app.route("/goals/add", methods=["POST"])
def goals_add():
    rank = request.form.get("rank", "C")
    name = request.form.get("goal", "").strip()
    if not name or rank not in RANKS:
        flash("Укажите название цели и допустимый ранг A, B или C.", "danger")
        return redirect(url_for("goals"))
    if rank == "A":
        active_a = models.query_one(
            "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1"
        )["c"]
        if active_a >= 2:
            flash("Нельзя иметь больше двух активных целей ранга A.", "danger")
            return redirect(url_for("goals"))
    models.execute(
        "INSERT INTO goals (goal, result, deadline, serves, process, norm, "
        "minimum, trigger, weekly_metric, rank) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            name,
            request.form.get("result", ""),
            request.form.get("deadline", ""),
            request.form.get("serves", ""),
            request.form.get("process", ""),
            request.form.get("norm", ""),
            request.form.get("minimum", ""),
            request.form.get("trigger", ""),
            request.form.get("weekly_metric", ""),
            rank,
        ),
    )
    flash("Цель добавлена.", "success")
    return redirect(url_for("goals"))


@app.route("/goals/<int:goal_id>/edit", methods=["POST"])
def goals_edit(goal_id):
    goal = models.query_one("SELECT * FROM goals WHERE id = ?", (goal_id,))
    if not goal:
        flash("Цель не найдена.", "danger")
        return redirect(url_for("goals"))
    rank = request.form.get("rank", goal["rank"])
    name = request.form.get("goal", goal["goal"]).strip()
    if not name or rank not in RANKS:
        flash("Укажите название цели и допустимый ранг A, B или C.", "danger")
        return redirect(url_for("goals"))
    if goal["active"] and rank == "A" and goal["rank"] != "A":
        active_a = models.query_one(
            "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1"
        )["c"]
        if active_a >= 2:
            flash("Нельзя иметь больше двух активных целей ранга A.", "danger")
            return redirect(url_for("goals"))
    models.execute(
        "UPDATE goals SET goal=?, result=?, deadline=?, serves=?, process=?, "
        "norm=?, minimum=?, trigger=?, weekly_metric=?, rank=? WHERE id=?",
        (
            name,
            request.form.get("result", goal["result"]),
            request.form.get("deadline", goal["deadline"]),
            request.form.get("serves", goal["serves"]),
            request.form.get("process", goal["process"]),
            request.form.get("norm", goal["norm"]),
            request.form.get("minimum", goal["minimum"]),
            request.form.get("trigger", goal["trigger"]),
            request.form.get("weekly_metric", goal["weekly_metric"]),
            rank,
            goal_id,
        ),
    )
    flash("Цель обновлена.", "success")
    return redirect(url_for("goals"))


@app.route("/goals/<int:goal_id>/delete", methods=["POST"])
def goals_delete(goal_id):
    models.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
    flash("Цель удалена.", "success")
    return redirect(url_for("goals"))


@app.route("/goals/<int:goal_id>/toggle", methods=["POST"])
def goals_toggle(goal_id):
    goal = models.query_one("SELECT * FROM goals WHERE id = ?", (goal_id,))
    if goal:
        new_active = 0 if goal["active"] else 1
        if new_active and goal["rank"] == "A":
            active_a = models.query_one(
                "SELECT COUNT(*) AS c FROM goals WHERE rank = 'A' AND active = 1 "
                "AND id != ?", (goal_id,)
            )["c"]
            if active_a >= 2:
                flash("Нельзя иметь больше двух активных целей ранга A.", "danger")
                return redirect(url_for("goals"))
        models.execute("UPDATE goals SET active = ? WHERE id = ?", (new_active, goal_id))
    return redirect(url_for("goals"))


# ---------------------------------------------------------------------------
# 2. Календарь-блоки
# ---------------------------------------------------------------------------
@app.route("/calendar")
def calendar():
    ws = week_params()
    monday = date.fromisoformat(ws)
    blocks = agenda.local_blocks()
    goals = models.query('SELECT id, goal, rank FROM goals ORDER BY id')
    return render_template(
        'calendar.html', blocks=blocks, goals=goals, schedule=agenda.make_agenda(monday, 7, blocks),
        week_start=ws, week_range=week_label(monday), current_week=ws == models.week_start(),
        previous_week=(monday - timedelta(weeks=1)).isoformat(),
        next_week=(monday + timedelta(weeks=1)).isoformat(),
        refresh_minutes=google_calendar.REFRESH_MINUTES,
    )


@app.route('/schedule/<view>')
def schedule_fragment(view):
    """Только чтение SQLite: обновляет видимое расписание без перезагрузки страницы."""
    if view == 'today':
        day = date.today()
        return render_template('_agenda_today.html', schedule=agenda.make_agenda(day, 1)), 200, {
            'X-Journal-Day': day.isoformat(),
        }
    if view == 'week':
        return render_template('_agenda_week.html', schedule=agenda.make_agenda(date.fromisoformat(week_params()), 7))
    abort(404)


def calendar_redirect():
    try:
        ws = validated_week(request.form.get('week', ''))
    except ValueError:
        ws = None
    return redirect(url_for('calendar', week=ws))


@app.route('/calendar/google/<action>', methods=['POST'])
def calendar_google(action):
    try:
        if action == 'connect':
            google_calendar.connect(request.form.get('feed_url', ''))
            flash('Google Calendar подключён. События видны в расписании.', 'success')
        elif action == 'refresh':
            google_calendar.refresh(force=True)
            flash('Расписание Google Calendar обновлено.', 'success')
        elif action == 'disconnect':
            google_calendar.disconnect()
            flash('Google Calendar отключён. Локальные блоки сохранены.', 'success')
        else:
            abort(404)
    except google_calendar.CalendarError as error:
        flash(str(error), 'danger')
    return calendar_redirect()


def calendar_values():
    weekday = request.form.get("weekday", type=int)
    duration = request.form.get("duration", type=int)
    title = request.form.get("title", "").strip()
    priority = request.form.get("priority", "B")
    start = request.form.get("time", "")
    if (weekday not in range(7) or duration not in range(5, 1441)
            or not title or priority not in RANKS or len(start) != 5):
        raise ValueError
    start = time.fromisoformat(start).strftime("%H:%M")
    goal_id = request.form.get("goal_id", "")
    if goal_id and not models.query_one("SELECT 1 FROM goals WHERE id=?", (goal_id,)):
        raise ValueError
    return weekday, start, duration, request.form.get("place", "").strip(), title, priority, goal_id or None


@app.route("/calendar/add", methods=["POST"])
def calendar_add():
    try:
        values = calendar_values()
    except ValueError:
        flash("Проверьте название, день, время и длительность блока (5–1440 мин).", "danger")
        return calendar_redirect()
    models.execute(
        "INSERT INTO calendar_blocks (weekday, time, duration, place, title, "
        "priority, goal_id) VALUES (?, ?, ?, ?, ?, ?, ?)", values,
    )
    flash("Блок добавлен.", "success")
    return calendar_redirect()


@app.route("/calendar/<int:block_id>/edit", methods=["POST"])
def calendar_edit(block_id):
    try:
        values = calendar_values()
    except ValueError:
        flash("Проверьте название, день, время и длительность блока (5–1440 мин).", "danger")
        return calendar_redirect()
    models.execute(
        "UPDATE calendar_blocks SET weekday=?, time=?, duration=?, place=?, "
        "title=?, priority=?, goal_id=? WHERE id=?", (*values, block_id),
    )
    flash("Блок обновлён.", "success")
    return calendar_redirect()


@app.route("/calendar/<int:block_id>/delete", methods=["POST"])
def calendar_delete(block_id):
    models.execute("DELETE FROM calendar_blocks WHERE id = ?", (block_id,))
    flash("Блок удалён.", "success")
    return calendar_redirect()


# ---------------------------------------------------------------------------
# 3. Трекер привычек
# ---------------------------------------------------------------------------
@app.route("/tracker")
def tracker():
    habits = models.query("SELECT * FROM habits ORDER BY id")
    days = models.last_days(7)
    marks = models.query(
        "SELECT * FROM habit_marks WHERE date >= ? ORDER BY date",
        (days[0],),
    )
    mark_map = {(m["habit_id"], m["date"]): m for m in marks}
    return render_template(
        "tracker.html", habits=habits, days=days, mark_map=mark_map
    )


@app.route("/tracker/habit/add", methods=["POST"])
def tracker_habit_add():
    name = request.form.get("name", "").strip()
    if name:
        models.execute(
            "INSERT INTO habits (name, goal_id) VALUES (?, ?)",
            (name, request.form.get("goal_id") or None),
        )
    return redirect(url_for("tracker"))


@app.route("/tracker/habit/<int:habit_id>/delete", methods=["POST"])
def tracker_habit_delete(habit_id):
    models.execute("DELETE FROM habit_marks WHERE habit_id = ?", (habit_id,))
    models.execute("DELETE FROM habits WHERE id = ?", (habit_id,))
    return redirect(url_for("tracker"))


@app.route("/tracker/mark", methods=["POST"])
def tracker_mark():
    """Отметка ✔/✘ через AJAX. При ✘ обязательна причина."""
    data = request.get_json(silent=True)
    try:
        if not isinstance(data, dict):
            raise ValueError
        habit_id = data.get("habit_id")
        if type(habit_id) is not int or not 0 < habit_id <= 2**63 - 1:
            raise ValueError
        day = date.fromisoformat(data.get("date", models.today_str()))
        if day > date.today():
            raise ValueError
        date_str = day.isoformat()
        mark = data.get("mark")
        if type(mark) is not int or mark not in (0, 1):
            raise ValueError
        reason = data.get("reason", "")
        if not isinstance(reason, str) or len(reason) > 500:
            raise ValueError
        reason = reason.strip() if mark == 0 else ""
    except (TypeError, ValueError):
        return jsonify(ok=False, error="Проверьте дату, отметку и причину пропуска."), 400
    if not models.query_one("SELECT 1 FROM habits WHERE id = ?", (habit_id,)):
        return jsonify(ok=False, error="Привычка не найдена."), 400
    if mark == 0 and not reason:
        return jsonify(ok=False, error="Укажите причину пропуска."), 400
    done_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    models.execute(
        "INSERT INTO habit_marks (date, habit_id, mark, reason, done_at) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(date, habit_id) DO UPDATE SET mark=excluded.mark, "
        "reason=excluded.reason, done_at=CASE WHEN habit_marks.mark=excluded.mark "
        "THEN habit_marks.done_at ELSE excluded.done_at END",
        (date_str, habit_id, mark, reason, done_at),
    )
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# 4. Планы «если — то»
# ---------------------------------------------------------------------------
@app.route("/if-then")
def if_then():
    plans = models.query(
        "SELECT p.*, h.name AS habit_name FROM if_then_plans p "
        "LEFT JOIN habits h ON h.id = p.habit_id ORDER BY p.id"
    )
    habits = models.query("SELECT id, name FROM habits ORDER BY id")
    return render_template("if_then.html", plans=plans, habits=habits)


@app.route("/if-then/add", methods=["POST"])
def if_then_add():
    condition = request.form.get("condition", "").strip()
    action = request.form.get("action", "").strip()
    if condition and action:
        models.execute(
            "INSERT INTO if_then_plans (condition, action, habit_id) "
            "VALUES (?, ?, ?)",
            (condition, action, request.form.get("habit_id") or None),
        )
    return redirect(url_for("if_then"))


@app.route("/if-then/<int:plan_id>/delete", methods=["POST"])
def if_then_delete(plan_id):
    models.execute("DELETE FROM if_then_plans WHERE id = ?", (plan_id,))
    return redirect(url_for("if_then"))


# ---------------------------------------------------------------------------
# 5. Стартовый ритуал
# ---------------------------------------------------------------------------
@app.route("/ritual")
def ritual():
    blocks = models.query(
        "SELECT DISTINCT block FROM ritual_steps ORDER BY block"
    )
    steps = models.query("SELECT * FROM ritual_steps ORDER BY block, step_order")
    grouped = {}
    for b in blocks:
        grouped[b["block"]] = [
            s for s in steps if s["block"] == b["block"]
        ]
    return render_template("ritual.html", grouped=grouped)


@app.route("/ritual/add", methods=["POST"])
def ritual_add():
    block = request.form.get("block", "").strip()
    text = request.form.get("text", "").strip()
    if block and text:
        max_order = models.query_one(
            "SELECT MAX(step_order) AS m FROM ritual_steps WHERE block = ?",
            (block,),
        )["m"] or 0
        models.execute(
            "INSERT INTO ritual_steps (block, step_order, step_type, text) "
            "VALUES (?, ?, ?, ?)",
            (block, max_order + 1, request.form.get("step_type", "physical"), text),
        )
    return redirect(url_for("ritual"))


@app.route("/ritual/<int:step_id>/delete", methods=["POST"])
def ritual_delete(step_id):
    models.execute("DELETE FROM ritual_steps WHERE id = ?", (step_id,))
    return redirect(url_for("ritual"))


# ---------------------------------------------------------------------------
# 6. Отчёт без оценки
# ---------------------------------------------------------------------------
@app.route("/report")
def report():
    rows = models.query("SELECT * FROM reports ORDER BY date DESC LIMIT 14")
    recipient = models.get_setting("report_recipient", "")
    return render_template("report.html", reports=rows, recipient=recipient)


@app.route("/report/submit", methods=["POST"])
def report_submit():
    date_str = request.form.get("date", models.today_str())
    mark = 1 if request.form.get("mark") == "1" else 0
    recipient = request.form.get("recipient", "").strip()
    models.execute(
        "INSERT INTO reports (date, mark, recipient, sent_at) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(date) DO UPDATE SET mark=excluded.mark, "
        "recipient=excluded.recipient, sent_at=excluded.sent_at",
        (date_str, mark, recipient, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    )
    models.set_setting("report_recipient", recipient)
    flash("Отчёт отправлен (имитация). Без комментариев и оценок.", "success")
    return redirect(url_for("report"))


# ---------------------------------------------------------------------------
# 8. Anki / вспоминание
# ---------------------------------------------------------------------------
@app.route("/anki")
def anki():
    cards = models.query("SELECT * FROM cards ORDER BY id")
    due = models.due_cards()
    return render_template(
        "anki.html", cards=cards, due=due, due_count=len(due)
    )


@app.route("/anki/add", methods=["POST"])
def anki_add():
    question = request.form.get("question", "").strip()
    answer = request.form.get("answer", "").strip()
    if question and answer:
        models.execute(
            "INSERT INTO cards (question, answer, due_date) VALUES (?, ?, ?)",
            (question, answer, models.today_str()),
        )
    return redirect(url_for("anki"))


@app.route("/anki/<int:card_id>/delete", methods=["POST"])
def anki_delete(card_id):
    models.execute("DELETE FROM cards WHERE id = ?", (card_id,))
    return redirect(url_for("anki"))


@app.route("/anki/<int:card_id>/review", methods=["POST"])
def anki_review(card_id):
    card = models.query_one("SELECT * FROM cards WHERE id = ?", (card_id,))
    if not card:
        return jsonify({"ok": False, "error": "Карточка не найдена."}), 404
    quality = request.form.get("quality", type=int)
    if quality not in range(6):
        return jsonify(ok=False, error="Выберите оценку от 0 до 5."), 400
    if card["due_date"] and card["due_date"] > models.today_str():
        return jsonify(ok=False, error="Эту карточку ещё не нужно повторять."), 409
    updated = models.sm2_schedule(card, quality)
    models.execute(
        "UPDATE cards SET ease_factor=?, interval_days=?, repetitions=?, "
        "due_date=?, last_reviewed=? WHERE id=?",
        (
            updated["ease_factor"],
            updated["interval_days"],
            updated["repetitions"],
            updated["due_date"],
            updated["last_reviewed"],
            card_id,
        ),
    )
    return jsonify({"ok": True, **updated})


# ---------------------------------------------------------------------------
# 9. Маркеры восстановления
# ---------------------------------------------------------------------------
@app.route("/markers")
def markers():
    rows = models.query(
        "SELECT * FROM recovery_markers ORDER BY date DESC LIMIT 30"
    )
    chart = list(reversed(rows))
    return render_template("markers.html", markers=rows, chart=chart)


@app.route("/markers/add", methods=["POST"])
def markers_add():
    try:
        date_str = excel_import.iso_day(request.form.get("date") or models.today_str())
        if date_str > models.today_str():
            raise ValueError("дата не может быть в будущем")
        values = excel_import.recovery_values(
            request.form.get("sleep_hours"), request.form.get("resting_pulse"),
            request.form.get("wellbeing"),
        )
    except ValueError as error:
        flash(f"Маркеры не сохранены: {error}.", "danger")
        return redirect(url_for("markers"))
    models.execute(
        "INSERT INTO recovery_markers (date, sleep_hours, resting_pulse, wellbeing) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(date) DO UPDATE SET sleep_hours=excluded.sleep_hours, "
        "resting_pulse=excluded.resting_pulse, wellbeing=excluded.wellbeing",
        (date_str, *values),
    )
    flash("Маркеры сохранены.", "success")
    return redirect(url_for("markers"))


@app.route("/markers/<int:marker_id>/delete", methods=["POST"])
def markers_delete(marker_id):
    models.execute("DELETE FROM recovery_markers WHERE id = ?", (marker_id,))
    return redirect(url_for("markers"))


# ---------------------------------------------------------------------------
# 10. Энерго-аудит
# ---------------------------------------------------------------------------
@app.route("/energy")
def energy():
    today = models.today_str()
    try:
        date_str = min(excel_import.iso_day(request.args.get("date", today)), today)
    except ValueError:
        date_str = today
    entries = {row["period"]: row for row in models.query(
        "SELECT * FROM energy_audit WHERE date = ?", (date_str,),
    )}
    # Старые версии могли сохранить пустые и некалендарные даты.
    valid = ("date BETWEEN '0001-01-01' AND ? AND date(date, '+0 days') = date "
             "AND period IN ('morning', 'day', 'evening') AND energy BETWEEN 1 AND 5")
    first = models.query_one(f"SELECT MIN(date) AS day FROM energy_audit WHERE {valid}", (today,))["day"]
    first_day = date.fromisoformat(first) if first else None
    last_day = first_day + timedelta(days=6) if first_day else None
    analysis = models.query(
        "SELECT period, ROUND(AVG(energy), 2) AS avg_energy, COUNT(*) AS n "
        f"FROM energy_audit WHERE {valid} AND date BETWEEN ? AND ? GROUP BY period "
        "ORDER BY CASE period WHEN 'morning' THEN 0 WHEN 'day' THEN 1 ELSE 2 END",
        (today, first, last_day.isoformat()),
    ) if last_day else []
    best = max((row["avg_energy"] for row in analysis), default=None)
    best_periods = [row["period"] for row in analysis if row["avg_energy"] == best]
    history = models.query(
        "SELECT * FROM energy_audit ORDER BY date DESC LIMIT 30"
    )
    return render_template(
        "energy.html", date=date_str, entries=entries, analysis=analysis,
        audit_count=sum(row["n"] for row in analysis), best_periods=best_periods,
        audit_range=f"{first_day:%d.%m.%Y} — {last_day:%d.%m.%Y}" if first_day else None,
        history=history, period_labels={
            "morning": "Утро", "day": "День", "evening": "Вечер",
        },
    )


@app.route("/energy/add", methods=["POST"])
def energy_add():
    try:
        date_str = excel_import.iso_day(request.form.get("date") or models.today_str())
        entries = [(period, excel_import.number(request.form.get(period), "Энергия", 1, 5, True))
                   for period in ("morning", "day", "evening")]
        if date_str > models.today_str() or all(value is None for _, value in entries):
            raise ValueError
    except ValueError:
        flash("Укажите дату не позднее сегодняшней и хотя бы одну оценку энергии от 1 до 5.", "danger")
        return redirect(url_for("energy"))
    for period, value in entries:
        if value is not None:
            models.execute(
                "INSERT INTO energy_audit (date, period, energy) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(date, period) DO UPDATE SET energy=excluded.energy",
                (date_str, period, value),
            )
    flash("Оценки энергии сохранены.", "success")
    return redirect(url_for("energy", date=date_str))


# ---------------------------------------------------------------------------
# 11. Недельный обзор
# ---------------------------------------------------------------------------
def recovery_trends(markers):
    """Показывает изменение между первым и последним замером каждого показателя."""
    trends = []
    for key, label, unit in (("sleep_hours", "Сон", "ч"),
                             ("resting_pulse", "Пульс покоя", "уд/мин"),
                             ("wellbeing", "Самочувствие", "из 5")):
        values = [m[key] for m in markers if isinstance(m[key], (int, float))]
        change = None
        if len(values) >= 2:
            delta = round(values[-1] - values[0], 1)
            change = (f"{delta:+g}" if delta else "0").replace(".", ",")
        trends.append({"label": label, "unit": unit, "count": len(values), "change": change})
    return trends


@app.route("/weekly-review")
def weekly_review():
    ws = week_params()
    week_pct = models.overall_percent(ws)
    stats = models.habit_stats(ws)
    max_miss = max((s["max_streak_miss"] for s in stats), default=0) if week_pct is not None else None
    returns, pending, estimated = models.return_times(ws)
    reasons = models.reason_counts(ws)
    markers = models.query(
        "SELECT * FROM recovery_markers WHERE date >= ? AND date < ? "
        "ORDER BY date",
        (ws, (date.fromisoformat(ws) + timedelta(days=7)).isoformat()),
    )
    review = models.query_one(
        "SELECT * FROM weekly_reviews WHERE week_start = ?", (ws,)
    )
    totals_by_goal = {g['id']: dict(name=g['goal'], done=0, total=0)
                      for g in models.query("SELECT id, goal FROM goals ORDER BY id")}
    for habit in stats:
        goal_total = totals_by_goal.get(habit["goal_id"])
        if goal_total is not None:
            goal_total["done"] += habit["done"]
            goal_total["total"] += habit["total"]
    prev_ws = (date.fromisoformat(ws) - timedelta(days=7)).isoformat()
    next_ws = (date.fromisoformat(ws) + timedelta(days=7)).isoformat()
    return render_template(
        "weekly_review.html",
        week_start=ws, prev_week=prev_ws, next_week=next_ws,
        week_pct=week_pct, max_miss=max_miss, max_return=max(returns, default=None),
        pending=pending, estimated=estimated,
        reasons=reasons, markers=markers, review=review,
        goal_totals=list(totals_by_goal.values()), trends=recovery_trends(markers),
    )


@app.route("/weekly-review/save", methods=["POST"])
def weekly_review_save():
    try:
        ws = validated_week(request.form.get("week_start", models.today_str()))
    except ValueError:
        flash("Укажите действительную дату недели.", "danger")
        return redirect(url_for("weekly_review"))
    correction = request.form.get("correction", "").strip()
    models.execute(
        "INSERT INTO weekly_reviews (week_start, correction) VALUES (?, ?) "
        "ON CONFLICT(week_start) DO UPDATE SET correction=excluded.correction",
        (ws, correction),
    )
    flash("Корректировка сохранена.", "success")
    return redirect(url_for("weekly_review", week=ws))


# ---------------------------------------------------------------------------
# 12. Протокол пропуска
# ---------------------------------------------------------------------------
def skip_reminders(recent_only=False):
    """Подсказывает слот в пределах суток с момента фиксации пропуска."""
    now = datetime.now()
    rows = models.query(
        "SELECT s.id, s.created_at, h.name, g.id AS goal_id, g.minimum "
        "FROM skip_protocol s LEFT JOIN habits h ON h.id = s.habit_id "
        "LEFT JOIN goals g ON g.id = h.goal_id WHERE s.minimum_done = 0 "
        "ORDER BY s.created_at DESC, s.id DESC"
    )
    if not rows:
        return {}
    by_goal = {}
    for block in models.query("SELECT * FROM calendar_blocks WHERE goal_id IS NOT NULL ORDER BY time, id"):
        try:
            start = time.fromisoformat(block["time"])
        except (TypeError, ValueError):
            continue
        by_goal.setdefault(block["goal_id"], []).append((block["weekday"], start, block["title"]))

    reminders = {}
    for row in rows:
        try:
            recorded = datetime.fromisoformat(row["created_at"])
            deadline = recorded + timedelta(hours=24)
        except (TypeError, ValueError, OverflowError):
            continue
        expired = now > deadline
        if recent_only and expired:
            continue
        slot = None
        for offset in range(2):
            day = recorded.date() + timedelta(days=offset)
            for weekday, start, title in by_goal.get(row["goal_id"], []):
                if weekday != day.weekday():
                    continue
                when = datetime.combine(day, start)
                if recorded <= when <= deadline:
                    slot = (when, title)
                    break
            if slot:
                break
        reminders[row["id"]] = {
            "name": row["name"], "minimum": row["minimum"], "expired": expired,
            "deadline": deadline.strftime("%d.%m · %H:%M"),
            "slot": slot[0].strftime("%d.%m · %H:%M") if slot else None,
            "slot_title": slot[1] if slot else None,
            "slot_passed": slot is not None and now > slot[0],
        }
    return reminders


@app.route("/skip-protocol")
def skip_protocol():
    skips = models.query(
        "SELECT s.*, h.name AS habit_name FROM skip_protocol s "
        "LEFT JOIN habits h ON h.id = s.habit_id ORDER BY s.date DESC, s.id DESC"
    )
    habits = models.query("SELECT id, name FROM habits ORDER BY id")
    return render_template("skip_protocol.html", skips=skips, habits=habits, reminders=skip_reminders())


@app.route("/skip-protocol/add", methods=["POST"])
def skip_protocol_add():
    habit_id = request.form.get("habit_id") or None
    reason = request.form.get("reason", "")
    try:
        day = excel_import.iso_day(request.form.get("date") or models.today_str())
        if day > models.today_str() or reason not in SKIP_REASONS:
            raise ValueError
        if habit_id and not models.query_one("SELECT 1 FROM habits WHERE id=?", (habit_id,)):
            raise ValueError
    except ValueError:
        flash("Проверьте привычку, дату и причину пропуска.", "danger")
        return redirect(url_for("skip_protocol"))
    models.execute(
        "INSERT INTO skip_protocol (habit_id, date, reason) VALUES (?, ?, ?)",
        (habit_id, day, reason),
    )
    flash("Пропуск зафиксирован. Следующий шаг — заземление.", "success")
    return redirect(url_for("skip_protocol"))


@app.route("/skip-protocol/<int:skip_id>/update", methods=["POST"])
def skip_protocol_update(skip_id):
    models.execute(
        "UPDATE skip_protocol SET grounding_done=?, minimum_done=?, "
        "correction=? WHERE id=?",
        (
            1 if request.form.get("grounding_done") else 0,
            1 if request.form.get("minimum_done") else 0,
            request.form.get("correction", ""),
            skip_id,
        ),
    )
    return redirect(url_for("skip_protocol"))


@app.route("/skip-protocol/<int:skip_id>/delete", methods=["POST"])
def skip_protocol_delete(skip_id):
    models.execute("DELETE FROM skip_protocol WHERE id = ?", (skip_id,))
    return redirect(url_for("skip_protocol"))


# ---------------------------------------------------------------------------
# 13. Защитный контур
# ---------------------------------------------------------------------------
@app.route("/protection")
def protection():
    markers = models.query("SELECT * FROM stop_markers ORDER BY id")
    answers = models.query(
        "SELECT question, answer FROM obsessiveness_answers"
    )
    answer_map = {a["question"]: a["answer"] for a in answers}
    settings = {
        "weekly_load_ceiling": models.get_setting("weekly_load_ceiling", ""),
        "sleep_min": models.get_setting("sleep_min", "7"),
        "sleep_max": models.get_setting("sleep_max", "9"),
        "free_day": models.get_setting("free_day", ""),
        "deload_week": models.get_setting("deload_week", ""),
        "external_controller": models.get_setting("external_controller", ""),
        "plan_b": models.get_setting("plan_b", ""),
    }
    # Признаки навязчивости: список вопросов + сохранённые ответы.
    obs = [{"q": q, "a": answer_map.get(q, 0)} for q in OBSESSIVENESS_QUESTIONS]
    obs_count = sum(1 for o in obs if o["a"])
    return render_template(
        "protection.html", settings=settings, markers=markers,
        obs=obs, obs_count=obs_count,
    )


@app.route("/protection/save", methods=["POST"])
def protection_save():
    for key in (
        "weekly_load_ceiling", "sleep_min", "sleep_max", "free_day",
        "deload_week", "external_controller", "plan_b",
    ):
        models.set_setting(key, request.form.get(key, "").strip())
    # Стоп-маркеры: сохраняем активность.
    for m in models.query("SELECT * FROM stop_markers"):
        key = "marker_%s" % m["id"]
        models.execute(
            "UPDATE stop_markers SET active = ? WHERE id = ?",
            (1 if request.form.get(key) else 0, m["id"]),
        )
    # Тест на навязчивость.
    models.execute("DELETE FROM obsessiveness_answers")
    for i, q in enumerate(OBSESSIVENESS_QUESTIONS):
        models.execute(
            "INSERT INTO obsessiveness_answers (question, answer) VALUES (?, ?)",
            (q, 1 if request.form.get("obs_%d" % i) else 0),
        )
    flash("Защитный контур сохранён.", "success")
    return redirect(url_for("protection"))


@app.route("/protection/marker/add", methods=["POST"])
def protection_marker_add():
    text = request.form.get("text", "").strip()
    if text:
        models.execute("INSERT INTO stop_markers (text, active) VALUES (?, 1)", (text,))
    return redirect(url_for("protection"))


@app.route("/protection/marker/<int:marker_id>/delete", methods=["POST"])
def protection_marker_delete(marker_id):
    models.execute("DELETE FROM stop_markers WHERE id = ?", (marker_id,))
    return redirect(url_for("protection"))


# ---------------------------------------------------------------------------
# 14. План внедрения
# ---------------------------------------------------------------------------
@app.route("/implementation")
def implementation():
    phase = models.get_setting("implementation_phase", "0")
    progress = {
        r["task_key"]: r["done"]
        for r in models.query("SELECT * FROM implementation_progress")
    }
    return render_template(
        "implementation.html", phases=IMPLEMENTATION_PHASES,
        current_phase=phase, progress=progress,
    )


@app.route("/implementation/phase", methods=["POST"])
def implementation_phase():
    phase = request.form.get("phase", "0")
    if phase in ("0", "1", "2", "3"):
        models.set_setting("implementation_phase", phase)
    return redirect(url_for("implementation"))


@app.route("/implementation/task", methods=["POST"])
def implementation_task():
    key = request.form.get("task_key", "")
    done = 1 if request.form.get("done") else 0
    models.execute(
        "INSERT INTO implementation_progress (task_key, done) VALUES (?, ?) "
        "ON CONFLICT(task_key) DO UPDATE SET done=excluded.done",
        (key, done),
    )
    return redirect(url_for("implementation"))


# ---------------------------------------------------------------------------
# 16. Импорт/экспорт Excel
# ---------------------------------------------------------------------------
GOAL_HEADERS = excel_import.HEADERS["Цели"]


def _export_workbook():
    """Формирует .xlsx со всеми данными приложения."""
    wb = openpyxl.Workbook()

    # Цели
    ws = wb.active
    ws.title = "Цели"
    ws.append(GOAL_HEADERS)
    for g in models.query("SELECT * FROM goals ORDER BY id"):
        ws.append([
            g["goal"], g["result"], g["deadline"], g["serves"], g["process"],
            g["norm"], g["minimum"], g["trigger"], g["weekly_metric"], g["rank"],
        ])

    # Привычки
    ws = wb.create_sheet("Привычки")
    ws.append(["Привычка", "Цель"])
    for h in models.query("SELECT * FROM habits ORDER BY id"):
        ws.append([h["name"], h["goal_id"] or ""])

    # Трекер
    ws = wb.create_sheet("Трекер")
    ws.append(["Дата", "Привычка", "Отметка", "Причина"])
    marks = models.query(
        "SELECT m.*, h.name AS habit_name FROM habit_marks m "
        "LEFT JOIN habits h ON h.id = m.habit_id ORDER BY m.date"
    )
    for m in marks:
        ws.append([
            m["date"], m["habit_name"] or m["habit_id"],
            "✔" if m["mark"] else "✘", m["reason"],
        ])

    # Маркеры восстановления
    ws = wb.create_sheet("Маркеры")
    ws.append(["Дата", "Сон (часы)", "Пульс покоя", "Самочувствие (1-5)"])
    for m in models.query("SELECT * FROM recovery_markers ORDER BY date"):
        ws.append([m["date"], m["sleep_hours"], m["resting_pulse"], m["wellbeing"]])

    # Обзоры
    ws = wb.create_sheet("Обзоры")
    ws.append(["Неделя (понедельник)", "Корректировка"])
    for r in models.query("SELECT * FROM weekly_reviews ORDER BY week_start"):
        ws.append([r["week_start"], r["correction"]])

    # Календарь
    ws = wb.create_sheet("Календарь")
    ws.append(["День недели (0-6)", "Время", "Длительность", "Место", "Название", "Приоритет"])
    for b in models.query("SELECT * FROM calendar_blocks ORDER BY weekday, time"):
        ws.append([b["weekday"], b["time"], b["duration"], b["place"], b["title"], b["priority"]])

    # Планы «если — то»
    ws = wb.create_sheet("Если-то")
    ws.append(["Условие", "Действие", "Привычка"])
    for p in models.query(
        "SELECT p.*, h.name AS habit_name FROM if_then_plans p "
        "LEFT JOIN habits h ON h.id = p.habit_id ORDER BY p.id"
    ):
        ws.append([p["condition"], p["action"], p["habit_name"] or ""])

    # Энерго-аудит
    ws = wb.create_sheet("Энергия")
    ws.append(["Дата", "Период", "Энергия (1-5)"])
    for e in models.query("SELECT * FROM energy_audit ORDER BY date, period"):
        ws.append([e["date"], e["period"], e["energy"]])

    # Карточки Anki
    ws = wb.create_sheet("Карточки")
    ws.append(["Вопрос", "Ответ"])
    for c in models.query("SELECT * FROM cards ORDER BY id"):
        ws.append([c["question"], c["answer"]])

    # Отчёты
    ws = wb.create_sheet("Отчёты")
    ws.append(["Дата", "Отметка", "Адресат"])
    for r in models.query("SELECT * FROM reports ORDER BY date"):
        ws.append([r["date"], "✔" if r["mark"] else "✘", r["recipient"]])

    # Снимок журнала сохраняет связи и настройки, но не секрет и кеш Google.
    tables = models.query("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    for table in tables:
        name = table["name"]
        if name.startswith("sqlite_") or name in ("google_calendar", "google_events"):
            continue
        sheet = wb.create_sheet(name)
        columns = models.query(f'PRAGMA table_info("{name}")')
        sheet.append([column["name"] for column in columns])
        for row in models.query(f'SELECT * FROM "{name}"'):
            sheet.append(list(row))

    for sheet in wb.worksheets:
        sheet.freeze_panes = "A2"
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


@app.route("/import-export")
def import_export():
    return render_template("import_export.html")


@app.route("/export.xlsx")
def export_xlsx():
    buf = _export_workbook()
    filename = "super-disciplina-%s.xlsx" % models.today_str()
    return send_file(
        buf, as_attachment=True, download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/template.xlsx")
def template_xlsx():
    """Пустой шаблон для заполнения и последующего импорта."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, headers in excel_import.HEADERS.items():
        sheet = wb.create_sheet(name)
        sheet.append(headers)
        sheet.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(
        buf, as_attachment=True, download_name="shablon-import.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/import", methods=["POST"])
def import_xlsx():
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Выберите файл .xlsx для импорта.", "danger")
        return redirect(url_for("import_export"))

    try:
        wb = openpyxl.load_workbook(io.BytesIO(file.read()), read_only=True, data_only=True)
    except Exception:
        flash("Не удалось прочитать файл. Убедитесь, что это .xlsx.", "danger")
        return redirect(url_for("import_export"))
    try:
        imported = excel_import.import_workbook(wb)
    except ValueError as error:
        flash(f"Импорт отменён. {error}", "danger")
    else:
        summary = "; ".join(f"{name}: {count}" for name, count in imported.items())
        flash(f"Импорт завершён. {summary}.", "success")
    finally:
        wb.close()
    return redirect(url_for("import_export"))


# ---------------------------------------------------------------------------
# 17. Настройки
# ---------------------------------------------------------------------------
@app.route("/settings")
def settings():
    return render_template("settings.html", s={
        "theme": models.get_setting("theme", "dark"),
        "morning_reminder": models.get_setting("morning_reminder", "07:00"),
        "evening_reminder": models.get_setting("evening_reminder", "21:00"),
        "report_recipient": models.get_setting("report_recipient", ""),
    })


@app.route("/settings/save", methods=["POST"])
def settings_save():
    theme = request.form.get("theme", "dark")
    if theme not in ("dark", "light"):
        theme = "dark"
    models.set_setting("theme", theme)
    models.set_setting("morning_reminder", request.form.get("morning_reminder", "07:00"))
    models.set_setting("evening_reminder", request.form.get("evening_reminder", "21:00"))
    models.set_setting("report_recipient", request.form.get("report_recipient", "").strip())
    flash("Настройки сохранены.", "success")
    return redirect(url_for("settings"))


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    models.init_db()
    # Сокет уже открыт, когда браузер делает первый запрос.
    with make_server("127.0.0.1", 5000, app, threaded=True) as server:
        stop_calendar = Event()
        Thread(target=google_calendar.monitor, args=(stop_calendar,), daemon=True).start()
        try:
            if "--open-browser" in sys.argv:
                webbrowser.open("http://localhost:5000")
            server.serve_forever()
        finally:
            stop_calendar.set()
