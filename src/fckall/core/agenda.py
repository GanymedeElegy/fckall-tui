"""Единое расписание: недельные блоки и снимок событий Google."""

from datetime import datetime, time, timedelta, timezone

from fckall.core import google_calendar
from fckall.core import models

UTC = timezone.utc


def local_time(day, clock=time.min):
    # Используем смещение Mac на дату события, а не на текущую дату.
    return datetime.combine(day, clock).astimezone(UTC)


def duration_label(minutes):
    hours, minutes = divmod(minutes, 60)
    return ' '.join(part for part in (f'{hours} ч' if hours else '', f'{minutes} мин' if minutes or not hours else '') if part)


def total_minutes(intervals):
    """Длина объединения интервалов (пересечения не считаются дважды)."""
    seconds = 0
    last = None
    for start, end in sorted(intervals):
        remaining = max(start, last) if last else start
        if end > remaining:
            seconds += (end - remaining).total_seconds()
        last = max(last, end) if last else end
    return round(seconds / 60)


def local_blocks():
    return models.query('SELECT * FROM calendar_blocks ORDER BY weekday, time, id')


def make_agenda(first, length, blocks=None, now=None):
    end = first + timedelta(days=length)
    now = datetime.now(UTC) if now is None else now
    state, events = google_calendar.snapshot(first, end)
    if blocks is None:
        blocks = local_blocks()

    google = []
    for row in events:
        item = {**dict(row), 'source': 'google', 'priority': ''}
        if row['all_day']:
            item['start'], item['end'] = row['starts_at'], row['ends_at']
        else:
            item['start'], item['end'] = (datetime.fromisoformat(row[key]) for key in ('starts_at', 'ends_at'))
        google.append(item)

    local = []
    # Вчерашний блок может продолжаться после полуночи.
    for offset in range(-1, length):
        day = first + timedelta(days=offset)
        for row in blocks:
            if row['weekday'] != day.weekday():
                continue
            start = local_time(day, time.fromisoformat(row['time']))
            local.append({**dict(row), 'source': 'local', 'all_day': False, 'busy': True,
                          'start': start, 'end': start + timedelta(minutes=row['duration'])})

    days = []
    for offset in range(length):
        day = first + timedelta(days=offset)
        start, stop = local_time(day), local_time(day + timedelta(days=1))
        all_day = [item for item in google if item['all_day'] and item['start'] <= day.isoformat() < item['end']]
        rows = []
        for item in local + google:
            if item['all_day'] or not (item['start'] < stop and (item['end'] > start or start <= item['start'])):
                continue
            left, right = max(start, item['start']), min(stop, item['end'])
            label = left.astimezone().strftime('%H:%M')
            until = '24:00' if right == stop else right.astimezone().strftime('%H:%M')
            rows.append({**item, 'left': left, 'right': right, 'label': label,
                         'until': until if right != left else '', 'conflict': False,
                         'ongoing': left <= now < right})

        rows.sort(key=lambda item: (item['left'], item['source'] != 'local', item['title'].casefold()))
        occupied = [(item['left'], item['right']) for item in rows
                    if item['source'] == 'google' and item['busy'] and item['right'] > item['left']]
        local_rows = [item for item in rows if item['source'] == 'local']
        for item in local_rows:
            item['conflict'] = any(item['left'] < right and item['right'] > left for left, right in occupied)
        days.append({
            'date': day, 'today': day == now.astimezone().date(), 'rows': rows, 'all_day': all_day,
            'local_count': len(local_rows), 'google_count': len(rows) - len(local_rows) + len(all_day),
            'local_duration': duration_label(sum(round((item['right'] - item['left']).total_seconds() / 60) for item in local_rows)),
            'busy_duration': duration_label(total_minutes(occupied)),
            'conflicts': sum(item['conflict'] for item in local_rows),
            'next': next((item for item in rows if item['left'] > now), None),
            'ongoing': [item for item in rows if item['ongoing']],
        })
    return {'google': state, 'days': days}
