# -*- coding: utf-8 -*-
"""Веб-приложение «Супер-дисциплина».

Локальный журнал по документу требований `changes.txt`.
Интернет нужен только для обновления подключённого Google Calendar.

Запуск: двойной клик по run.command (или `python app.py`).
"""

import io
import os
import secrets
import sys
import tempfile
import webbrowser
from datetime import date, timedelta
from threading import Event, Thread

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

from fckall.core import agenda
from fckall.core import anki_media
from fckall.core import google_calendar
from fckall.core import models
from fckall.services import (
    analysis as analysis_service,
    anki as anki_service,
    calendar as calendar_service,
    constants,
    dashboard as dashboard_service,
    data as data_service,
    goals as goals_service,
    habits as habits_service,
    planning as planning_service,
    settings as settings_service,
    sleep as sleep_service,
)
from fckall.services.errors import NotFoundError, ServiceError

app = Flask(
    __name__,
    template_folder=os.path.join(models.PROJECT_ROOT, "templates"),
    static_folder=os.path.join(models.PROJECT_ROOT, "static"),
)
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
# Справочники (реэкспорт из services.constants для обратной совместимости)
# ---------------------------------------------------------------------------
WEEKDAYS = constants.WEEKDAYS
WEEKDAYS_SHORT = constants.WEEKDAYS_SHORT
MONTHS = constants.MONTHS

RANKS = constants.RANKS
RANK_LABELS = constants.RANK_LABELS
PRIORITY_COLORS = constants.PRIORITY_COLORS

SKIP_REASONS = constants.SKIP_REASONS
SKIP_CORRECTIONS = constants.SKIP_CORRECTIONS
OBSESSIVENESS_QUESTIONS = constants.OBSESSIVENESS_QUESTIONS
IMPLEMENTATION_PHASES = constants.IMPLEMENTATION_PHASES


# ---------------------------------------------------------------------------
# Контекст шаблонов
# ---------------------------------------------------------------------------
@app.context_processor
def inject_globals():
    day_key = models.today_str()
    return {
        "theme": models.get_setting("theme", "dark"),
        "get_setting": models.get_setting,
        "today": day_key,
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
        "nav_badges": dashboard_service.get_nav_badges(),
    }


def get_goals():
    """Список целей (id, goal) для выпадающих списков в шаблонах."""
    return goals_service.list_goal_choices()


def week_params():
    """Возвращает week_start из query-параметра или текущую неделю."""
    return constants.resolve_week(request.args.get("week"))


def validated_week(value):
    return constants.validated_week(value)


# ---------------------------------------------------------------------------
# Главная: журнал дня и критерии недели
# ---------------------------------------------------------------------------
def week_label(monday):
    return constants.week_label(monday)


@app.route("/")
def dashboard():
    state = dashboard_service.get_dashboard_state(week=request.args.get("week"))
    starter_flags = state.pop("starter_flags")
    starter_steps = [
        ("Выберите одну цель", "Запишите минимум на трудный день.", url_for("goals"), starter_flags["goals"]),
        ("Поставьте блок", "Назначьте время и место.", url_for("calendar", _anchor="local-blocks"), starter_flags["blocks"]),
        ("Добавьте привычку", "Поставьте первую отметку после действия.", url_for("tracker"), starter_flags["habits"]),
    ]
    weekly_rev = state.pop("weekly_rev")
    workflow_steps = [
        {
            "step": "1",
            "title": "Утро · Сон и план",
            "desc": "Внесите сон/пульс и посмотрите блоки дня.",
            "done": bool(state["fresh_marker"]),
            "url": url_for("sleep", _anchor='diary') if state['rhythm'] and state['rhythm']['active'] else url_for('markers'),
            "cta": "Записать ночь" if state['rhythm'] and state['rhythm']['active'] else "Маркеры",
        },
        {
            "step": "2",
            "title": "День · Блоки и минимум",
            "desc": "Отмечайте ✔ или ✘ сразу после блока; в трудный день делайте минимум.",
            "done": bool(state["habits"]) and state["habit_open"] == 0,
            "url": url_for("tracker"),
            "cta": "Трекер",
        },
        {
            "step": "3",
            "title": "Вечер · Факт и карточки",
            "desc": "Повторите Anki и зафиксируйте сухой факт дня без оценок.",
            "done": bool(state["today_report"]) or (
                state["anki_summary"]["decks"] > 0 and state["anki_summary"]["ready"] == 0
            ),
            "url": url_for("report"),
            "cta": "Отчёт",
        },
        {
            "step": "4",
            "title": "Неделя · 1 правка",
            "desc": "Раз в неделю смотрите причины пропусков и меняйте 1 элемент среды.",
            "done": bool(weekly_rev and weekly_rev["correction"].strip()),
            "url": url_for("weekly_review"),
            "cta": "Обзор",
        },
    ]
    return render_template(
        "dashboard.html",
        **state,
        starter_steps=starter_steps if not all(step[3] for step in starter_steps) else [],
        workflow_steps=workflow_steps,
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
    data = goals_service.list_goals()
    return render_template("goals.html", goals=data["goals"], active_a=data["active_a"])


@app.route("/goals/add", methods=["POST"])
def goals_add():
    try:
        goals_service.create_goal(
            request.form.get("goal", ""),
            request.form.get("rank", "C"),
            result=request.form.get("result", ""),
            deadline=request.form.get("deadline", ""),
            serves=request.form.get("serves", ""),
            process=request.form.get("process", ""),
            norm=request.form.get("norm", ""),
            minimum=request.form.get("minimum", ""),
            trigger=request.form.get("trigger", ""),
            weekly_metric=request.form.get("weekly_metric", ""),
        )
        flash("Цель добавлена.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("goals"))


@app.route("/goals/<int:goal_id>/edit", methods=["POST"])
def goals_edit(goal_id):
    fields = {}
    for key in (
        "goal", "rank", "result", "deadline", "serves", "process",
        "norm", "minimum", "trigger", "weekly_metric",
    ):
        if key in request.form:
            fields[key] = request.form.get(key)
    try:
        goals_service.update_goal(goal_id, **fields)
        flash("Цель обновлена.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("goals"))


@app.route("/goals/<int:goal_id>/delete", methods=["POST"])
def goals_delete(goal_id):
    goals_service.delete_goal(goal_id)
    flash("Цель удалена. Связанные привычки и блоки сохранены без привязки.", "success")
    return redirect(url_for("goals"))


@app.route("/goals/<int:goal_id>/toggle", methods=["POST"])
def goals_toggle(goal_id):
    try:
        goals_service.toggle_goal(goal_id)
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("goals"))


# ---------------------------------------------------------------------------
# 2. Календарь-блоки
# ---------------------------------------------------------------------------
@app.route("/calendar")
def calendar():
    state = calendar_service.get_calendar_state(week=request.args.get("week"), days=7)
    return render_template("calendar.html", sleep_conflicts=sleep_service.conflicts(sleep_service.daily_context()), **state)


@app.route('/schedule/<view>')
def schedule_fragment(view):
    """Только чтение SQLite: обновляет видимое расписание без перезагрузки страницы."""
    if view == 'today':
        info = calendar_service.get_today_schedule()
        return render_template('_agenda_today.html', schedule=info["schedule"]), 200, {
            'X-Journal-Day': info["day_key"],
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
            calendar_service.connect_google_feed(request.form.get('feed_url', ''))
            flash('Google Calendar подключён. События видны в расписании.', 'success')
        elif action == 'refresh':
            calendar_service.sync_google_feed(force=True)
            flash('Расписание Google Calendar обновлено.', 'success')
        elif action == 'disconnect':
            calendar_service.disconnect_google_feed()
            flash('Google Calendar отключён. Локальные блоки сохранены.', 'success')
        else:
            abort(404)
    except ServiceError as error:
        flash(str(error), 'danger')
    return calendar_redirect()


@app.route("/calendar/add", methods=["POST"])
def calendar_add():
    try:
        calendar_service.create_block(
            weekday=request.form.get("weekday", type=int),
            start_time=request.form.get("time", ""),
            duration=request.form.get("duration", type=int),
            title=request.form.get("title", ""),
            priority=request.form.get("priority", "B"),
            place=request.form.get("place", ""),
            goal_id=request.form.get("goal_id", "") or None,
        )
        flash("Блок добавлен.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return calendar_redirect()


@app.route("/calendar/<int:block_id>/edit", methods=["POST"])
def calendar_edit(block_id):
    try:
        calendar_service.update_block(
            block_id,
            weekday=request.form.get("weekday", type=int),
            start_time=request.form.get("time", ""),
            duration=request.form.get("duration", type=int),
            title=request.form.get("title", ""),
            priority=request.form.get("priority", "B"),
            place=request.form.get("place", ""),
            goal_id=request.form.get("goal_id", "") or None,
        )
        flash("Блок обновлён.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return calendar_redirect()


@app.route("/calendar/<int:block_id>/delete", methods=["POST"])
def calendar_delete(block_id):
    calendar_service.delete_block(block_id)
    flash("Блок удалён.", "success")
    return calendar_redirect()


# ---------------------------------------------------------------------------
# 3. Трекер привычек
# ---------------------------------------------------------------------------
@app.route("/tracker")
def tracker():
    state = habits_service.get_tracker_state()
    return render_template("tracker.html", **state)


@app.route("/tracker/habit/add", methods=["POST"])
def tracker_habit_add():
    name = request.form.get("name", "").strip()
    if name:
        habits_service.create_habit(name, request.form.get("goal_id") or None)
        flash("Привычка добавлена.", "success")
    return redirect(url_for("tracker"))


@app.route("/tracker/habit/<int:habit_id>/toggle", methods=["POST"])
def tracker_habit_toggle(habit_id):
    new_active = habits_service.toggle_habit(habit_id)
    if new_active is not None:
        flash("Привычка возвращена в активные." if new_active else "Привычка поставлена на паузу.", "success")
    return redirect(url_for("tracker"))


@app.route("/tracker/habit/<int:habit_id>/delete", methods=["POST"])
def tracker_habit_delete(habit_id):
    habits_service.delete_habit(habit_id)
    flash("Привычка удалена.", "success")
    return redirect(url_for("tracker"))


@app.route("/tracker/mark", methods=["POST"])
def tracker_mark():
    """Отметка ✔/✘ через AJAX. При ✘ обязательна причина."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(ok=False, error="Проверьте дату, отметку и причину пропуска."), 400
    try:
        habits_service.set_habit_mark(
            habit_id=data.get("habit_id"),
            date_str=data.get("date", models.today_str()),
            mark=data.get("mark"),
            reason=data.get("reason", ""),
        )
    except ServiceError as err:
        return jsonify(ok=False, error=str(err)), 400
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# 4. Планы «если — то»
# ---------------------------------------------------------------------------
@app.route("/if-then")
def if_then():
    state = planning_service.get_if_then_state()
    return render_template("if_then.html", **state)


@app.route("/if-then/add", methods=["POST"])
def if_then_add():
    condition = request.form.get("condition", "").strip()
    action = request.form.get("action", "").strip()
    if condition and action:
        planning_service.create_if_then_plan(condition, action, request.form.get("habit_id") or None)
        flash("План «если — то» добавлен.", "success")
    return redirect(url_for("if_then"))


@app.route("/if-then/<int:plan_id>/delete", methods=["POST"])
def if_then_delete(plan_id):
    planning_service.delete_if_then_plan(plan_id)
    return redirect(url_for("if_then"))


# ---------------------------------------------------------------------------
# 5. Стартовый ритуал
# ---------------------------------------------------------------------------
@app.route("/ritual")
def ritual():
    state = planning_service.get_ritual_state()
    return render_template("ritual.html", grouped=state["grouped"])


@app.route("/ritual/add", methods=["POST"])
def ritual_add():
    block = request.form.get("block", "").strip()
    text = request.form.get("text", "").strip()
    if block and text:
        planning_service.create_ritual_step(block, text, request.form.get("step_type", "physical"))
    return redirect(url_for("ritual"))


@app.route("/ritual/<int:step_id>/delete", methods=["POST"])
def ritual_delete(step_id):
    planning_service.delete_ritual_step(step_id)
    return redirect(url_for("ritual"))


# ---------------------------------------------------------------------------
# 6. Отчёт без оценки
# ---------------------------------------------------------------------------
@app.route("/report")
def report():
    state = analysis_service.get_reports()
    return render_template("report.html", **state)


@app.route("/report/submit", methods=["POST"])
def report_submit():
    try:
        analysis_service.submit_report(
            mark=request.form.get("mark"),
            date_str=request.form.get("date") or models.today_str(),
            recipient=request.form.get("recipient", ""),
        )
        flash("Отчёт зафиксирован. Только факт — без комментариев и оценок.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("report"))


# ---------------------------------------------------------------------------
# 8. Карточки: планировщик Anki и импорт колод
# ---------------------------------------------------------------------------
@app.template_filter('anki_parts')
def anki_parts(text):
    for i, part in enumerate(anki_media.TOKEN.split(text)):
        if i % 2:
            mime = anki_media.TYPES.get(os.path.splitext(part)[1])
            if mime:
                yield mime.split('/')[0], url_for('anki_file', key=part)
                continue
            part = anki_media.placeholder(part)
        yield 'text', part


@app.get('/anki/media/<key>')
def anki_file(key):
    path = anki_media.directory(models.DB_PATH) / key
    mime = anki_media.TYPES.get(path.suffix)
    if not anki_media.KEY.fullmatch(key) or not mime or path.is_symlink() or not path.is_file():
        abort(404)
    response = send_file(path, mimetype=mime, conditional=True)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.route("/anki", endpoint="anki")
def anki_page():
    deck_id = request.args.get("deck", type=int)
    try:
        state = anki_service.get_anki_state(deck_id)
    except NotFoundError:
        abort(404)
    return render_template("anki.html", **state)


@app.route("/anki/add", methods=["POST"], endpoint="anki_add")
def anki_add_card():
    deck_id = request.form.get("deck_id", type=int) or models.ensure_deck()
    try:
        res = anki_service.create_card(
            request.form.get("question") or "",
            request.form.get("answer") or "",
            deck_id=deck_id,
        )
        flash("Карточка добавлена в колоду.", "success")
        return redirect(url_for("anki", deck=res["deck_id"]))
    except ServiceError as err:
        flash(str(err), "danger")
        return redirect(url_for("anki", deck=deck_id))


@app.route("/anki/import", methods=["POST"], endpoint="anki_import")
def anki_import_file():
    upload = request.files.get("file")
    if upload is None or not (upload.filename or "").strip():
        flash("Колода не загружена: выберите файл .apkg, .colpkg или .anki2.", "danger")
        return redirect(url_for("anki"))
    try:
        res = anki_service.import_apkg_bytes(upload.read(), upload.filename)
    except ServiceError as err:
        flash(str(err), "danger")
        return redirect(url_for("anki"))
    if not res["added"]:
        flash(f"В файле не нашлось новых карточек. Пропущено повторов: {res['skipped']}.", "info")
    else:
        message = f"Загружено карточек: {res['added']}."
        if res["skipped"]:
            message += f" Уже были в колоде: {res['skipped']}."
        flash(message, "success")
    if res['media_count']:
        flash(f"Карточек с медиафайлами в архиве: {res['media_count']}.", 'info')
    return redirect(url_for("anki", deck=res["first_deck"]))


@app.route("/anki/<int:card_id>/delete", methods=["POST"], endpoint="anki_delete")
def anki_delete_card(card_id):
    deck_id = anki_service.delete_card(card_id)
    return redirect(url_for("anki", deck=deck_id))


@app.route("/anki/deck/<int:deck_id>/delete", methods=["POST"], endpoint="anki_deck_delete")
def anki_delete_deck(deck_id):
    anki_service.delete_deck(deck_id)
    flash("Колода удалена вместе с карточками.", "success")
    return redirect(url_for("anki"))


@app.route("/anki/deck/<int:deck_id>/settings", methods=["POST"],
           endpoint="anki_deck_settings")
def anki_deck_settings(deck_id):
    raw = {}
    for field in (
        "new_per_day", "reviews_per_day", "graduating_interval",
        "easy_interval", "maximum_interval", "interval_modifier",
        "learn_steps", "relearn_steps",
    ):
        if field in request.form:
            raw[field] = request.form.get(field)
    try:
        updated = anki_service.update_deck_settings(deck_id, **raw)
    except NotFoundError:
        abort(404)
    if updated:
        flash("Настройки колоды сохранены.", "success")
    return redirect(url_for("anki", deck=deck_id))


@app.route("/anki/<int:card_id>/review", methods=["POST"], endpoint="anki_review")
def anki_review_card(card_id):
    try:
        result = anki_service.review_card(
            card_id,
            rating=request.form.get("rating", type=int),
            quality=request.form.get("quality", type=int),
        )
    except NotFoundError as err:
        return jsonify({"ok": False, "error": str(err)}), 404
    except ServiceError as err:
        return jsonify({"ok": False, "error": str(err)}), 400
    return jsonify({"ok": True, **result})


# ---------------------------------------------------------------------------
# 9. Маркеры восстановления
# ---------------------------------------------------------------------------
@app.route("/markers")
def markers():
    state = analysis_service.get_markers()
    return render_template("markers.html", markers=state["markers"], chart=state["chart"])


@app.route("/markers/add", methods=["POST"])
def markers_add():
    try:
        analysis_service.save_marker(
            date_str=request.form.get("date") or models.today_str(),
            sleep_hours=request.form.get("sleep_hours"),
            resting_pulse=request.form.get("resting_pulse"),
            wellbeing=request.form.get("wellbeing"),
        )
        flash("Маркеры сохранены.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("markers"))


@app.route("/markers/<int:marker_id>/delete", methods=["POST"])
def markers_delete(marker_id):
    analysis_service.delete_marker(marker_id)
    return redirect(url_for("markers"))


# ---------------------------------------------------------------------------
# 9b. Режим сна (изолированный модуль)
# ---------------------------------------------------------------------------
@app.route("/sleep")
def sleep():
    return render_template("sleep.html", **sleep_service.get_state())


@app.route("/sleep/diary", methods=["POST"])
def sleep_diary():
    try:
        sleep_service.save_entry(
            request.form.get("wake_date") or request.form.get("date"),
            request.form.get("bed_time"),
            request.form.get("wake_time"),
            request.form.get("sleep_latency_min"),
            request.form.get("night_wake_min"),
            request.form.get("sleepiness"),
            request.form.get("caffeine_time", ""),
            bool(request.form.get("alcohol")),
            request.form.get("note", ""),
            late_reason=request.form.get('late_reason', ''), morning_light=bool(request.form.get('morning_light')),
            nap_min=request.form.get('nap_min'), resting_pulse=request.form.get('resting_pulse'),
            wellbeing=request.form.get('wellbeing'),
        )
        flash("Ночь записана.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("sleep"))


@app.route("/sleep/diary/<int:entry_id>/delete", methods=["POST"])
def sleep_diary_delete(entry_id):
    sleep_service.delete_entry(entry_id)
    return redirect(url_for("sleep", _anchor="diary"))


@app.route("/sleep/profile", methods=["POST"])
def sleep_profile():
    try:
        sleep_service.save_profile(request.form.get("target_wake_time"),
                                   request.form.get("target_sleep_minutes"), request.form.get('cutoff', 9),
                                   request.form.get('wind_down', 60), request.form.getlist('ritual'))
        flash("План обновлён.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("sleep"))


@app.post('/sleep/shift')
def sleep_shift():
    try:
        sleep_service.start_shift(request.form.get('baseline'), request.form.get('pace'))
        flash('План сдвига запущен.', 'success')
    except ServiceError as err:
        flash(str(err), 'danger')
    return redirect(url_for('sleep'))


@app.post('/sleep/evening-checkin')
def sleep_evening():
    try:
        sleep_service.evening_checkin(request.form.getlist('done'))
        flash('Отбой записан. Утром проверьте время в дневнике.', 'success')
    except ServiceError as err:
        flash(str(err), 'danger')
    return redirect(url_for('sleep'))


@app.post('/sleep/if-then')
def sleep_if_then():
    try:
        sleep_service.add_plan(request.form.get('reason'))
    except ServiceError as err:
        flash(str(err), 'danger')
    return redirect(url_for('if_then'))


@app.post('/sleep/minimum')
def sleep_minimum():
    models.execute('UPDATE sleep_profile SET minimum_date=? WHERE id=1',
                   ('' if request.form.get('reset') else models.today_str(),))
    return redirect(url_for('dashboard', _anchor='routine-title'))


@app.route("/sleep/screening", methods=["POST"])
def sleep_screening():
    flags = request.form.getlist("flags")
    sleep_service.save_screening(flags, bool(request.form.get("acknowledged")))
    flash("Ответы сохранены. Это не диагноз.", "success")
    return redirect(url_for("sleep", _anchor="protocol"))


@app.route("/sleep/window/start", methods=["POST"])
def sleep_window_start():
    try:
        tib = sleep_service.start_window()
        flash(f"Окно сна начато: {tib // 60} ч {tib % 60:02d} мин. Меняем не чаще раза в неделю.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("sleep", _anchor="protocol"))


@app.route("/sleep/window/review", methods=["POST"])
def sleep_window_review():
    try:
        tib, reason = sleep_service.apply_window_review()
        flash(f"Новое окно: {tib} мин. {reason}", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("sleep", _anchor="protocol"))


@app.route("/sleep/window/stop", methods=["POST"])
def sleep_window_stop():
    sleep_service.stop_window()
    flash("Окно сна остановлено. Время подъёма остаётся ориентиром.", "success")
    return redirect(url_for("sleep", _anchor="protocol"))


# ---------------------------------------------------------------------------
# 10. Энерго-аудит
# ---------------------------------------------------------------------------
@app.route("/energy")
def energy():
    state = analysis_service.get_energy_audit(request.args.get("date"))
    return render_template("energy.html", **state)


@app.route("/energy/add", methods=["POST"])
def energy_add():
    try:
        date_str = analysis_service.save_energy_audit(
            date_str=request.form.get("date") or models.today_str(),
            morning=request.form.get("morning"),
            day=request.form.get("day"),
            evening=request.form.get("evening"),
        )
        flash("Оценки энергии сохранены.", "success")
        return redirect(url_for("energy", date=date_str))
    except ServiceError as err:
        flash(str(err), "danger")
        return redirect(url_for("energy"))


# ---------------------------------------------------------------------------
# 11. Недельный обзор
# ---------------------------------------------------------------------------
def recovery_trends(markers):
    return analysis_service.recovery_trends(markers)


@app.route("/weekly-review")
def weekly_review():
    state = analysis_service.get_weekly_review(request.args.get("week"))
    return render_template("weekly_review.html", **state)


@app.route("/weekly-review/save", methods=["POST"])
def weekly_review_save():
    try:
        ws = analysis_service.save_weekly_review(
            request.form.get("week_start", models.today_str()),
            request.form.get("correction", ""),
        )
        flash("Корректировка сохранена.", "success")
        return redirect(url_for("weekly_review", week=ws))
    except ServiceError as err:
        flash(str(err), "danger")
        return redirect(url_for("weekly_review"))


# ---------------------------------------------------------------------------
# 12. Протокол пропуска
# ---------------------------------------------------------------------------
def skip_reminders(recent_only=False):
    return analysis_service.get_skip_reminders(recent_only=recent_only)


@app.route("/skip-protocol")
def skip_protocol():
    state = analysis_service.get_skip_protocol()
    return render_template("skip_protocol.html", **state)


@app.route("/skip-protocol/add", methods=["POST"])
def skip_protocol_add():
    try:
        analysis_service.add_skip_protocol(
            reason=request.form.get("reason", ""),
            date_str=request.form.get("date") or models.today_str(),
            habit_id=request.form.get("habit_id") or None,
        )
        flash("Пропуск зафиксирован. Следующий шаг — заземление.", "success")
    except ServiceError as err:
        flash(str(err), "danger")
    return redirect(url_for("skip_protocol"))


@app.route("/skip-protocol/<int:skip_id>/update", methods=["POST"])
def skip_protocol_update(skip_id):
    analysis_service.update_skip_protocol(
        skip_id,
        grounding_done=bool(request.form.get("grounding_done")),
        minimum_done=bool(request.form.get("minimum_done")),
        correction=request.form.get("correction", ""),
    )
    return redirect(url_for("skip_protocol"))


@app.route("/skip-protocol/<int:skip_id>/delete", methods=["POST"])
def skip_protocol_delete(skip_id):
    analysis_service.delete_skip_protocol(skip_id)
    return redirect(url_for("skip_protocol"))


# ---------------------------------------------------------------------------
# 13. Защитный контур
# ---------------------------------------------------------------------------
@app.route("/protection")
def protection():
    state = analysis_service.get_protection()
    return render_template(
        "protection.html",
        settings=state["settings"],
        markers=state["markers"],
        obs=state["obs"],
        obs_count=state["obs_count"],
        signals=state['signals'],
    )


@app.route("/protection/save", methods=["POST"])
def protection_save():
    settings_values = {
        key: request.form.get(key, "") for key in analysis_service.PROTECTION_SETTING_KEYS
    }
    active_marker_ids = [
        m["id"]
        for m in models.query("SELECT id FROM stop_markers")
        if request.form.get(f"marker_{m['id']}")
    ]
    obs_flags = [
        bool(request.form.get(f"obs_{i}"))
        for i in range(len(OBSESSIVENESS_QUESTIONS))
    ]
    try:
        analysis_service.save_protection(
            settings_values,
            active_marker_ids=active_marker_ids,
            obs_flags=obs_flags,
        )
        flash("Защитный контур сохранён.", "success")
    except ServiceError as err:
        flash(str(err), 'danger')
    return redirect(url_for("protection"))


@app.route("/protection/marker/add", methods=["POST"])
def protection_marker_add():
    text = request.form.get("text", "").strip()
    if text:
        analysis_service.add_stop_marker(text)
    return redirect(url_for("protection"))


@app.route("/protection/marker/<int:marker_id>/delete", methods=["POST"])
def protection_marker_delete(marker_id):
    analysis_service.delete_stop_marker(marker_id)
    return redirect(url_for("protection"))


# ---------------------------------------------------------------------------
# 14. План внедрения
# ---------------------------------------------------------------------------
@app.route("/implementation")
def implementation():
    state = planning_service.get_implementation_state()
    return render_template("implementation.html", **state)


@app.route("/implementation/phase", methods=["POST"])
def implementation_phase():
    phase = request.form.get("phase", "0")
    if phase in ("0", "1", "2", "3"):
        planning_service.set_implementation_phase(phase)
    return redirect(url_for("implementation"))


@app.route("/implementation/task", methods=["POST"])
def implementation_task():
    try:
        planning_service.set_implementation_task(
            request.form.get("task_key", ""),
            bool(request.form.get("done")),
        )
    except ServiceError:
        pass
    return redirect(url_for("implementation"))


# ---------------------------------------------------------------------------
# 16. Импорт/экспорт Excel и резервная копия SQLite
# ---------------------------------------------------------------------------
GOAL_HEADERS = data_service.GOAL_HEADERS


def _export_workbook():
    return data_service.export_excel_bytes()


@app.route("/import-export")
def import_export():
    return render_template("import_export.html")


@app.route("/export.xlsx")
def export_xlsx():
    buf = data_service.export_excel_bytes()
    filename = "super-disciplina-%s.xlsx" % models.today_str()
    return send_file(
        buf, as_attachment=True, download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/template.xlsx")
def template_xlsx():
    """Пустой шаблон для заполнения и последующего импорта."""
    buf = data_service.template_excel_bytes()
    return send_file(
        buf, as_attachment=True, download_name="shablon-import.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/backup.db")
def backup_db():
    """Согласованная резервная копия SQLite через Online Backup API."""
    fd, tmp_path = tempfile.mkstemp(prefix="fckall-web-backup-", suffix=".db")
    os.close(fd)
    try:
        data_service.create_db_backup(tmp_path)
        with open(tmp_path, "rb") as fh:
            buf = io.BytesIO(fh.read())
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    buf.seek(0)
    filename = "super-disciplina-%s.db" % models.today_str()
    return send_file(
        buf,
        as_attachment=True,
        download_name=filename,
        mimetype="application/x-sqlite3",
    )


@app.route("/import", methods=["POST"])
def import_xlsx():
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Выберите файл .xlsx для импорта.", "danger")
        return redirect(url_for("import_export"))
    try:
        imported = data_service.import_excel_bytes(file.read())
    except ServiceError as err:
        flash(str(err), "danger")
    else:
        summary = "; ".join(f"{name}: {count}" for name, count in imported.items())
        flash(f"Импорт завершён. {summary}.", "success")
    return redirect(url_for("import_export"))


# ---------------------------------------------------------------------------
# 17. Настройки
# ---------------------------------------------------------------------------
@app.route("/settings")
def settings():
    return render_template("settings.html", s=settings_service.get_settings())


@app.route("/settings/save", methods=["POST"])
def settings_save():
    settings_service.save_settings(
        theme=request.form.get("theme", "dark"),
        morning_reminder=request.form.get("morning_reminder", "07:00"),
        evening_reminder=request.form.get("evening_reminder", "21:00"),
        report_recipient=request.form.get("report_recipient", ""),
    )
    flash("Настройки сохранены.", "success")
    return redirect(url_for("settings"))


@app.route("/settings/theme", methods=["POST"])
def settings_theme():
    """Быстрое переключение тёмной и светлой темы прямо из меню."""
    next_theme = settings_service.toggle_theme()
    if request.is_json or request.headers.get("X-Requested-With") == "fetch":
        return jsonify(ok=True, theme=next_theme)
    ref = request.form.get("next") or request.referrer
    if ref and ref.startswith("/"):
        return redirect(ref)
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------
def main(argv=None):
    """Запуск локального веб-сервера Flask (порт 5000)."""
    args = sys.argv[1:] if argv is None else list(argv)
    models.init_db()
    # Сокет уже открыт, когда браузер делает первый запрос.
    with make_server("127.0.0.1", 5000, app, threaded=True) as server:
        stop_calendar = Event()
        Thread(target=google_calendar.monitor, args=(stop_calendar,), daemon=True).start()
        try:
            if "--open-browser" in args:
                webbrowser.open("http://localhost:5000")
            server.serve_forever()
        finally:
            stop_calendar.set()


if __name__ == "__main__":
    main()
