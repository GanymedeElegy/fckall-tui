# -*- coding: utf-8 -*-
"""Дневник, сдвиг режима и связь с восстановлением и нагрузкой."""

import json
from datetime import date, datetime, timedelta

from fckall.core import agenda, excel_import, models, sleep as calc
from fckall.services.constants import WEEKDAYS
from fckall.services.errors import ValidationError

SCREENING_FLAGS = (
    ("breathing", "Храп с остановками дыхания или подозрение на апноэ"),
    ("sleep_attacks", "Приступы сна или внезапная непреодолимая сонливость"),
    ("drowsy_driving", "Засыпаю или почти засыпаю за рулём"),
    ("bipolar", "Биполярное расстройство"),
    ("epilepsy", "Эпилепсия"),
    ("pregnancy", "Беременность"),
    ("heart", "Нестабильное состояние сердца или давления"),
    ("depression", "Тяжёлая депрессия или кризисное состояние"),
    ("shift_work", "Сменный график или ночные смены"),
)
FLAG_KEYS = {key for key, _ in SCREENING_FLAGS}
FLAG_LABELS = dict(SCREENING_FLAGS)

TRAPS = {
    'Экран и видео': ('хочется открыть ещё одно видео', 'оставляю телефон заряжаться вне спальни'),
    'Работа': ('осталась незаконченная задача', 'записываю следующий шаг и закрываю ноутбук'),
    'Нет сонливости': ('сон не приходит', 'занимаюсь чем-то спокойным вне кровати до сонливости'),
    'Поздний кофеин': ('после отсечки хочется кофе', 'выбираю напиток без кофеина'),
    'Стресс и мысли': ('прокручиваю дела в голове', 'записываю тревогу и один шаг на завтра'),
    'Общение': ('разговор затягивается', 'договариваюсь продолжить завтра'),
    'Тренировка': ('поздно начинаю интенсивную тренировку', 'переношу её на более ранний слот'),
}
RITUAL = ['Записать первую задачу на завтра', 'Убрать телефон от кровати', 'Приглушить свет']


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _profile():
    models.execute(
        "INSERT OR IGNORE INTO sleep_profile "
        "(id, target_wake_time, target_sleep_minutes, window_mode) "
        "VALUES (1, '07:00', 480, 'stabilize')"
    )
    return models.query_one("SELECT * FROM sleep_profile WHERE id = 1")


def _screening():
    row = models.query_one("SELECT * FROM sleep_screening WHERE id = 1")
    if not row:
        return {"flags": [], "acknowledged": False, "updated_at": ""}
    try:
        flags = [flag for flag in json.loads(row["red_flags"] or "[]") if flag in FLAG_KEYS]
    except (ValueError, TypeError):
        flags = []
    return {"flags": flags, "acknowledged": bool(row["acknowledged"]),
            "updated_at": row["updated_at"] or ""}


def entries(limit=120):
    return models.query(
        "SELECT * FROM sleep_diary ORDER BY wake_date DESC LIMIT ?", (limit,)
    )


def get_state(reference=None):
    today = str(reference or models.today_str())
    profile = _profile()
    rows = models.query(
        "SELECT * FROM sleep_diary WHERE wake_date <= ? ORDER BY wake_date",
        (today,),
    )
    recent = list(reversed(rows[-60:]))
    summary = calc.seven_day_summary(rows, today)
    screening = _screening()
    window_min = (profile["window_tib_min"]
                  if profile["window_mode"] == "window" and profile["window_tib_min"]
                  else profile["target_sleep_minutes"])
    plan = calc.shift_plan(profile, rows)
    today_entry = next((row for row in rows if row["wake_date"] == today), None)

    suggestion = None
    if profile["window_mode"] == "stabilize":
        eligible = (len(rows) >= 14 and screening['acknowledged'] and not screening['flags']
                    and window_candidate(rows, profile))
        suggestion = {"kind": "start", "available": eligible,
                      "text": ("Можно перейти к окну сна." if eligible else
                               "Для окна нужны 14 ночей, ровный подъём около цели, эффективность ниже 85%, отсутствие сильной сонливости и скрининг.")}
    elif profile["window_started_date"]:
        window_rows = [r for r in rows if r["wake_date"] > profile["window_started_date"]]
        _new, reason = calc.review_window(window_rows, profile["window_tib_min"] or 360)
        suggestion = {"kind": "review", "available": len(window_rows) >= 6,
                      "text": reason, "nights": len(window_rows)}

    due_review = False
    if profile["window_mode"] == "window" and profile["window_started_date"]:
        try:
            elapsed = (date.fromisoformat(today)
                       - date.fromisoformat(profile["window_started_date"])).days
            due_review = elapsed >= 7 and suggestion and suggestion.get("available")
        except ValueError:
            due_review = False

    context = daily_context(today, profile, rows)
    usual = calc.usual_wake(rows, profile['target_wake_time'])
    return {
        'rhythm': context, 'usual': usual, 'traps': TRAPS,
        'suggest_shift': calc.delta(usual, profile['target_wake_time']) > 45,
        'trend': compare(today), 'corridor': corridor(rows, today, profile),
        'conflicts': conflicts(context),
        "profile": profile,
        "entries": recent,
        "night_rows": {row["id"]: calc.night_from_row(row) for row in recent},
        "summary": summary,
        "plan": plan,
        "window_min": window_min,
        "screening": screening,
        "screening_flags": SCREENING_FLAGS,
        "suggestion": suggestion,
        "due_review": due_review,
        "today_entry": today_entry,
        "today": today,
    }


def save_profile(target_wake_time, target_sleep_minutes, cutoff=9, wind_down=60, ritual=None):
    try:
        wake = calc.clock(target_wake_time)
        duration = int(target_sleep_minutes)
        cutoff, wind_down = int(cutoff), int(wind_down)
    except (ValueError, TypeError) as exc:
        raise ValidationError(f"Настройки не сохранены: {exc}.") from exc
    if not 420 <= duration <= 600:
        raise ValidationError("Целевая продолжительность сна — от 7 до 10 часов.")
    if not 8 <= cutoff <= 10 or not 30 <= wind_down <= 120:
        raise ValidationError('Проверьте время кофеина и подготовки ко сну.')
    profile = _profile()
    ritual = [s.strip() for s in (ritual or []) if s.strip()]
    if len(ritual) > 3 or any(len(s) > 100 for s in ritual):
        raise ValidationError('До трёх пунктов по 100 символов.')
    if profile['window_mode'] != 'stabilize' and (calc.clock_text(wake) != profile['target_wake_time']
                                                  or duration != profile['target_sleep_minutes']):
        raise ValidationError('Перед изменением цели остановите текущую программу.')
    with models.transaction() as conn:
        conn.execute('UPDATE sleep_profile SET target_wake_time=?,target_sleep_minutes=?, '
                     'caffeine_cutoff_hours=?,wind_down_min=?,ritual=?,updated_at=? WHERE id=1',
                     (calc.clock_text(wake), duration, cutoff, wind_down, '\n'.join(ritual), _now()))
        for key, limit in [('sleep_min', min), ('sleep_max', max)]:
            raw = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            try:
                bound = float(raw[0])
            except (ValueError, TypeError):
                bound = duration/60
            conn.execute('UPDATE settings SET value=? WHERE key=?', (f'{limit(bound,duration/60):g}', key))


def save_entry(wake_date, bed_time, wake_time, latency_min, night_wake_min,
               sleepiness=None, caffeine_time="", alcohol=False, note="", *, late_reason='',
               morning_light=False, nap_min=0, resting_pulse=None, wellbeing=None):
    today = models.today_str()
    try:
        day = date.fromisoformat(str(wake_date))
    except (ValueError, TypeError) as exc:
        raise ValidationError("Дата подъёма указана неверно.") from exc
    if day > date.fromisoformat(today):
        raise ValidationError("Нельзя записать ночь, которая ещё не закончилась.")
    try:
        value = calc.night(day, bed_time, wake_time, latency_min, night_wake_min)
    except ValueError as exc:
        raise ValidationError(f"Ночь не сохранена: {exc}.") from exc

    sleepy = None
    if str(sleepiness or "").strip() != "":
        try:
            sleepy = int(sleepiness)
        except (ValueError, TypeError) as exc:
            raise ValidationError("Сонливость указывается числом от 1 до 5.") from exc
        if not 1 <= sleepy <= 5:
            raise ValidationError("Сонливость указывается числом от 1 до 5.")
    caffeine = ""
    if str(caffeine_time or "").strip():
        try:
            caffeine = calc.clock_text(calc.clock(caffeine_time))
        except ValueError as exc:
            raise ValidationError(f"Время кофеина: {exc}.") from exc
    if len(str(note or "")) > 500:
        raise ValidationError("Заметка длиннее 500 символов не сохраняется.")

    try:
        nap = int(nap_min or 0)
        hours, pulse, mood = excel_import.recovery_values(round(value['asleep_min']/60, 1), resting_pulse, wellbeing)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f'Проверьте маркеры: {exc}') from exc
    if not 0 <= nap <= 360 or (late_reason and late_reason not in TRAPS):
        raise ValidationError('Проверьте дневной сон и причину опоздания.')
    profile = _profile()
    with models.transaction() as conn:
        history = conn.execute('SELECT * FROM sleep_diary WHERE wake_date < ? ORDER BY wake_date', (str(day),)).fetchall()
        plan = calc.shift_plan(profile, history)
        conn.execute(
        "INSERT INTO sleep_diary (wake_date, bed_time, wake_time, sleep_latency_min, "
        "night_wake_min, sleepiness, caffeine_time, alcohol, note, created_at, planned_wake, planned_bed, "
        "target_min, cutoff_hours, late_reason, morning_light, nap_min, previous_hours) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, (SELECT sleep_hours FROM recovery_markers WHERE date=?)) "
        "ON CONFLICT(wake_date) DO UPDATE SET bed_time=excluded.bed_time, "
        "wake_time=excluded.wake_time, sleep_latency_min=excluded.sleep_latency_min, "
        "night_wake_min=excluded.night_wake_min, sleepiness=excluded.sleepiness, "
        "caffeine_time=excluded.caffeine_time, alcohol=excluded.alcohol, note=excluded.note, "
        "late_reason=excluded.late_reason,morning_light=excluded.morning_light,nap_min=excluded.nap_min",
        (value["wake_date"], calc.clock_text(calc.clock(bed_time)),
         calc.clock_text(calc.clock(wake_time)), int(latency_min), int(night_wake_min),
         sleepy, caffeine, int(bool(alcohol)), str(note or '').strip(), _now(), plan['wake'], plan['bed'],
         profile['target_sleep_minutes'], profile['caffeine_cutoff_hours'], late_reason, int(bool(morning_light)), nap, str(day)),
        )
        conn.execute('INSERT INTO recovery_markers(date,sleep_hours,resting_pulse,wellbeing) VALUES (?,?,?,?) '
                     'ON CONFLICT(date) DO UPDATE SET sleep_hours=excluded.sleep_hours, '
                     'resting_pulse=coalesce(excluded.resting_pulse,resting_pulse),wellbeing=coalesce(excluded.wellbeing,wellbeing)',
                     (str(day), hours, pulse, mood))
        if profile['window_mode'] == 'window' and str(day) == today and (sleepy or 0) >= 4:
            conn.execute("UPDATE sleep_profile SET window_mode='stabilize',window_tib_min=NULL,window_started_date='' WHERE id=1")
    return value


def delete_entry(entry_id):
    with models.transaction() as conn:
        row = conn.execute('SELECT * FROM sleep_diary WHERE id=?', (entry_id,)).fetchone()
        if row:
            conn.execute('UPDATE recovery_markers SET sleep_hours=? WHERE date=?', (row['previous_hours'], row['wake_date']))
            conn.execute('DELETE FROM recovery_markers WHERE date=? AND sleep_hours IS NULL AND resting_pulse IS NULL AND wellbeing IS NULL', (row['wake_date'],))
            conn.execute('DELETE FROM sleep_diary WHERE id=?', (entry_id,))


def save_screening(flags, acknowledged):
    chosen = [flag for flag in flags if flag in FLAG_KEYS]
    if (chosen or not acknowledged) and _profile()['window_mode'] != 'stabilize':
        stop_window()
    models.execute(
        "INSERT INTO sleep_screening (id, red_flags, acknowledged, updated_at) "
        "VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET red_flags=excluded.red_flags, "
        "acknowledged=excluded.acknowledged, updated_at=excluded.updated_at",
        (json.dumps(chosen, ensure_ascii=False), 1 if acknowledged else 0, _now()),
    )


def _window_ready():
    screening = _screening()
    if screening["flags"]:
        raise ValidationError(
            "При отмеченных состояниях обсудите изменение режима сна с врачом."
        )
    if not screening["acknowledged"]:
        raise ValidationError("Сначала подтвердите, что приложение не заменяет лечение и диагноз.")
    return screening


def window_candidate(rows, profile):
    summary = calc.seven_day_summary(rows)
    return (summary['complete'] and summary['efficiency'] < 85 and summary['wake_spread_min'] <= 60
            and abs(calc.delta(calc.usual_wake(rows, ''), profile['target_wake_time'])) <= 45
            and not any((r['sleepiness'] or 0) >= 4 for r in rows[-7:]))


def start_window():
    _window_ready()
    today = models.today_str()
    rows = models.query(
        "SELECT * FROM sleep_diary WHERE wake_date <= ? ORDER BY wake_date", (today,)
    )
    try:
        tib = calc.initial_window(rows)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    profile = _profile()
    if profile['window_mode'] != 'stabilize' or not window_candidate(rows, profile):
        raise ValidationError('Окно доступно при стабильном подъёме, эффективности ниже 85% и без сильной сонливости.')
    models.execute(
        "UPDATE sleep_profile SET window_mode='window', window_tib_min=?, "
        "window_started_date=?, updated_at=? WHERE id=1",
        (tib, today, _now()),
    )
    return tib


def apply_window_review():
    _window_ready()
    profile = _profile()
    if profile["window_mode"] != "window" or not profile["window_started_date"]:
        raise ValidationError("Сначала начните окно сна.")
    today = models.today_str()
    rows = models.query(
        "SELECT * FROM sleep_diary WHERE wake_date > ? AND wake_date <= ? ORDER BY wake_date",
        (profile["window_started_date"], today),
    )
    new_tib, reason = calc.review_window(rows, profile["window_tib_min"] or calc.MIN_WINDOW_MIN)
    if (date.fromisoformat(today)-date.fromisoformat(profile['window_started_date'])).days < 7:
        raise ValidationError('Пересмотр доступен через неделю.')
    if len(rows) < 6:
        raise ValidationError("Для пересмотра нужно минимум 6 заполненных ночей после старта или прошлого изменения.")
    models.execute(
        "UPDATE sleep_profile SET window_tib_min=?, window_started_date=?, updated_at=? WHERE id=1",
        (new_tib, today, _now()),
    )
    return new_tib, reason


def stop_window():
    _profile()
    models.execute(
        "UPDATE sleep_profile SET window_mode='stabilize', window_tib_min=NULL, "
        "window_started_date='', updated_at=? WHERE id=1", (_now(),)
    )


def start_shift(baseline, pace):
    profile = _profile()
    if profile['window_mode'] != 'stabilize':
        raise ValidationError('Сначала остановите текущую программу.')
    try:
        distance = calc.delta(baseline, profile['target_wake_time'])
        step, days = {'gentle': (15, 1), 'standard': (30, 2), 'fast': (45, 2)}[pace]
    except (ValueError, KeyError) as exc:
        raise ValidationError('Проверьте исходный подъём и темп.') from exc
    if distance <= 0:
        raise ValidationError('Для сдвига на более раннее время укажите подъём позже цели (разница до 12 часов).')
    _window_ready()
    latest = entries(1)
    if latest and (latest[0]['sleepiness'] or 0) >= 4:
        raise ValidationError('Отложите сдвиг до восстановления бодрости.')
    if step == 45 and (not latest or latest[0]['wake_date'] != models.today_str()
                       or (latest[0]['sleepiness'] or 5) > 2
                       or calc.night_from_row(latest[0])['asleep_min'] < 420):
        raise ValidationError('Для быстрого темпа запишите сегодняшнюю ночь: от 7 ч сна и сонливость 1–2.')
    models.execute("UPDATE sleep_profile SET window_mode='shift', baseline_wake_time=?, "
                   'shift_started_at=?,shift_step_min=?,shift_every_days=?,updated_at=? WHERE id=1',
                   (baseline, models.today_str(), step, days, _now()))


def period_rows(end, length):
    start = date.fromisoformat(str(end))-timedelta(days=length-1)
    return models.query('SELECT * FROM sleep_diary WHERE wake_date BETWEEN ? AND ? ORDER BY wake_date',
                        (str(start), str(end)))


def week(end):
    profile = models.query_one('SELECT target_sleep_minutes FROM sleep_profile WHERE id=1')
    result = calc.summarize(period_rows(end, 7), end, profile[0] if profile else 480)
    trap = TRAPS.get(result['reason'])
    result['correction'] = (f'Если {trap[0]}, то {trap[1]}.' if trap and result['count'] >= 2 else
                            'Освободить последний час перед сном и придерживаться времени подъёма.')
    return result


def compare(end, length=42):
    """Сравниваем дни по дате подъёма; у каждого показателя свой знаменатель."""
    start = str(date.fromisoformat(str(end))-timedelta(days=length-1))
    observations = {}
    for r in models.query('SELECT date,period,energy FROM energy_audit WHERE date BETWEEN ? AND ? '
                          'AND energy BETWEEN 1 AND 5', (start, str(end))):
        observations.setdefault(r['date'], {})[r['period']] = r['energy']
    for r in models.query('SELECT date,avg(mark)*100 AS pct FROM habit_marks WHERE date BETWEEN ? AND ? '
                          'GROUP BY date', (start, str(end))):
        observations.setdefault(r['date'], {})['habits'] = r['pct']
    groups = {'В окне': [], 'Позже': [], 'До отсечки': [], 'После отсечки': []}
    for row in period_rows(end, length):
        values = observations.get(row['wake_date'])
        bed = row['planned_bed']
        if not values or not bed:
            continue
        offset = calc.delta(row['bed_time'], bed)
        if abs(offset) <= 30:
            groups['В окне'].append(values)
        elif offset > 30:
            groups['Позже'].append(values)
        if row['caffeine_time']:
            cutoff = calc.shifted(bed, -60*row['cutoff_hours'])
            groups['После отсечки' if calc.delta(row['caffeine_time'], cutoff) > 0 else 'До отсечки'].append(values)
    result = {}
    for label, days in groups.items():
        result[label] = {}
        for key in ('habits', 'morning', 'day', 'evening'):
            sample = [d[key] for d in days if key in d]
            if sample:
                result[label][key] = dict(avg=round(sum(sample)/len(sample), 1), n=len(sample))
    messages = []
    for key, label, unit in [('habits', 'Выполнение отмеченных привычек', '%'), ('morning', 'Энергия утром', '/5')]:
        a, b = result['В окне'].get(key), result['Позже'].get(key)
        if a and b and min(a['n'], b['n']) >= 2 and a['n']+b['n'] >= 7:
            messages.append(f"{label}: после отбоя в окне {a['avg']}{unit} ({a['n']} дн.), позже — {b['avg']}{unit} ({b['n']} дн.).")
    return dict(groups=result, messages=messages)


def daily_context(today=None, profile=None, rows=None, now=None):
    now = now or datetime.now()
    today = today or str(now.date())
    day = date.fromisoformat(today)
    profile = profile or models.query_one('SELECT * FROM sleep_profile WHERE id=1')
    if not profile:
        return None
    if rows is None:
        length = 7
        if profile['window_mode'] == 'shift':
            length = max(length, (day-date.fromisoformat(profile['shift_started_at'])).days)
        rows = period_rows(today, length)
    plan = calc.shift_plan(profile, rows)
    entry = rows[-1] if rows and rows[-1]['wake_date'] == today else None
    active = bool(rows or profile['updated_at'] or profile['ritual'])
    # До середины текущей ночи отбой относится к сегодняшнему утру, даже после 00:00.
    duration = profile['window_tib_min'] or profile['target_sleep_minutes']
    wake_at = datetime.combine(day, datetime.min.time()) + timedelta(minutes=calc.clock(plan['wake']))
    if entry or now >= wake_at - timedelta(minutes=duration//2):
        wake_at += timedelta(days=1)
    bed_at = wake_at - timedelta(minutes=duration)
    buffer = bed_at - timedelta(minutes=profile['wind_down_min'])
    checkins = {r['wake_date']: r['bed_checkin_at'] for r in models.query(
        'SELECT * FROM sleep_evening_checkins WHERE wake_date BETWEEN ? AND ?', (today, str(day+timedelta(days=1))))}
    stats = calc.summarize(rows, today, profile['target_sleep_minutes'])
    delay = calc.delta(entry['bed_time'], entry['planned_bed']) if entry and entry['planned_bed'] else 0
    sleepy = bool(entry and (entry['sleepiness'] or 0) >= 4)
    recovery = bool(entry and (delay > 45 or calc.night_from_row(entry)['asleep_min'] < 360 or sleepy))
    wake = entry['wake_time'] if entry else plan['wake']
    drift = calc.delta(wake, entry['planned_wake'] or plan['wake']) if entry else None
    return dict(active=active or bool(checkins), plan=plan, week=stats, drift=drift, recovery=recovery, sleepy=sleepy,
                minimum=profile['minimum_date'] == today, ritual=profile['ritual'].splitlines() or RITUAL,
                morning=not entry and 0 <= calc.clock(now.strftime('%H:%M'))-calc.clock(plan['wake']) < 360,
                morning_bed=checkins.get(today, '')[11:16], checked=str(wake_at.date()) in checkins,
                wake_date=str(wake_at.date()), bed_at=bed_at, buffer=buffer, light=calc.shifted(wake, 30),
                cutoff=calc.shifted(plan['bed'], -60*profile['caffeine_cutoff_hours']),
                free=WEEKDAYS[wake_at.weekday()] == models.get_setting('free_day', ''),
                evening=buffer <= now <= bed_at+timedelta(hours=3))


def conflicts(context):
    if not context or not context['active']:
        return []
    start, end = context['buffer'], context['bed_at']
    schedule = agenda.make_agenda(start.date(), (end.date()-start.date()).days+1)
    return sorted({r['title'] for d in schedule['days'] for r in d['rows']
                   if r['busy'] and r['left'] < end.astimezone() and r['right'] > start.astimezone()})


def corridor(rows, today, profile):
    end = date.fromisoformat(today)
    recent = {r['wake_date']: r for r in rows[-14:]}
    origin = calc.clock(profile['target_wake_time']) - 960
    bands = []
    for i in reversed(range(14)):
        day = end-timedelta(days=i)
        row = recent.get(str(day))
        segments = []
        if row and (value := calc.night_from_row(row)):
            left = (calc.clock(row['bed_time'])-origin) % 1440
            for x in (left, left-1440):
                size = min(1440, x+value['in_bed_min'])-max(0, x)
                if size > 0:
                    segments.append((max(0, x)/14.4, size/14.4))
        bands.append(dict(label=day.strftime('%d.%m'), row=row, segments=segments))
    return bands


def evening_checkin(items, now=None):
    now = now or datetime.now()
    _profile()
    context = daily_context(now=now)
    if abs((now-context['bed_at']).total_seconds()) > 6*3600:
        raise ValidationError('Отбой можно отметить в пределах шести часов от плана.')
    checked = [s for s in context['ritual'] if s in items]
    models.execute('INSERT OR IGNORE INTO sleep_evening_checkins VALUES (?,?,?)',
                   (context['wake_date'], now.isoformat(' ', 'seconds'), json.dumps(checked, ensure_ascii=False)))


def add_plan(reason):
    if reason not in TRAPS:
        raise ValidationError('Выберите причину позднего отбоя.')
    condition, action = TRAPS[reason]
    models.execute('INSERT INTO if_then_plans(condition,action) SELECT ?,? WHERE NOT EXISTS '
                   '(SELECT 1 FROM if_then_plans WHERE condition=? AND action=?)',
                   (condition, action, condition, action))
