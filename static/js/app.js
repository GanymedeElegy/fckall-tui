// Супер-дисциплина — общий клиентский JavaScript.
// Работает офлайн; модальное окно использует локальный Bootstrap.

// Токен сессии из <meta name="csrf-token">: сервер отклоняет POST без него.
function csrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
}

function csrfHeaders(extra) {
    var headers = { 'X-CSRF-Token': csrfToken() };
    Object.keys(extra || {}).forEach(function (name) { headers[name] = extra[name]; });
    return headers;
}

(function () {
    var toggle = document.querySelector('.nav-toggle');
    if (!toggle) { return; }
    var header = toggle.parentElement;
    function setOpen(open) {
        header.classList.toggle('menu-open', open);
        toggle.setAttribute('aria-expanded', String(open));
    }
    toggle.addEventListener('click', function () {
        setOpen(toggle.getAttribute('aria-expanded') !== 'true');
    });
    header.parentElement.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && header.classList.contains('menu-open') && toggle.offsetWidth) {
            setOpen(false);
            toggle.focus();
        }
    });
    document.body.classList.add('nav-ready');
})();

// ---------------------------------------------------------------------------
// Трекер привычек: отметка ✔/✘ через модальное окно
// ---------------------------------------------------------------------------
(function () {
    var dialog = document.getElementById('markModal');
    if (!dialog) { return; }
    var modal = new bootstrap.Modal(dialog);
    var reason = document.getElementById('markReason');
    var row = document.getElementById('reasonRow');
    var error = document.getElementById('markError');
    var save = document.getElementById('saveMark');
    var missed = document.getElementById('markMiss');
    var done = document.getElementById('markDone');
    var cell;

    function syncReason() {
        row.style.display = missed.checked ? 'block' : 'none';
        error.hidden = true;
    }

    document.querySelectorAll('.tracker-cell').forEach(function (button) {
        button.addEventListener('click', function () {
            if (save.disabled) { return; }
            cell = button;
            document.getElementById('markModalTitle').textContent =
                (cell.dataset.mark === '' ? 'Поставить отметку' : 'Изменить отметку') +
                ' · ' + cell.dataset.date.slice(8) + '.' + cell.dataset.date.slice(5, 7);
            done.checked = cell.dataset.mark !== '0';
            missed.checked = !done.checked;
            reason.value = cell.dataset.reason;
            syncReason();
            modal.show(button);
        });
    });
    done.addEventListener('change', syncReason);
    missed.addEventListener('change', function () { syncReason(); reason.focus(); });
    dialog.addEventListener('shown.bs.modal', function () {
        (missed.checked ? reason : done).focus();
    });
    dialog.addEventListener('hidden.bs.modal', function () { if (cell) { cell.focus(); } });
    save.addEventListener('click', async function () {
        error.hidden = true;
        if (missed.checked && !reason.value.trim()) {
            error.textContent = 'Укажите причину пропуска.';
            error.hidden = false;
            reason.focus();
            return;
        }
        save.disabled = true;
        try {
            var response = await fetch(dialog.dataset.saveUrl, {
                method: 'POST',
                headers: csrfHeaders({ 'Content-Type': 'application/json' }),
                body: JSON.stringify({ habit_id: Number(cell.dataset.habitId),
                    date: cell.dataset.date, mark: missed.checked ? 0 : 1, reason: reason.value })
            });
            var data = await response.json();
            if (!data.ok) { throw new Error(data.error || 'Ошибка сохранения.'); }
            window.location.reload();
        } catch (problem) {
            error.textContent = problem instanceof SyntaxError ? 'Не удалось сохранить отметку.' : problem.message;
            error.hidden = false;
            save.disabled = false;
        }
    });
})();

document.addEventListener('submit', function (event) {
    var message = event.target.getAttribute('data-confirm');
    if (message && !window.confirm(message)) { event.preventDefault(); }
});

// ---------------------------------------------------------------------------
// Anki / вспоминание
// ---------------------------------------------------------------------------
function showAnkiAnswer(btn) {
    var card = btn.closest('.anki-card');
    card.querySelector('.anki-answer').style.display = 'block';
    card.querySelector('.anki-rating').style.display = 'flex';
    btn.style.display = 'none';
}

function rateCard(cardId, quality) {
    var body = new URLSearchParams();
    body.append('quality', quality);
    fetch('/anki/' + cardId + '/review', {
        method: 'POST',
        headers: csrfHeaders({ 'Content-Type': 'application/x-www-form-urlencoded' }),
        body: body.toString()
    }).then(function (r) { return r.json(); })
      .then(function (data) {
          if (data.ok) {
              var card = document.querySelector('.anki-card[data-card="' + cardId + '"]');
              if (card) { card.remove(); }
              var dueCount = document.querySelectorAll('.anki-card').length;
              if (dueCount === 0) { window.location.reload(); }
          }
      });
}

// ---------------------------------------------------------------------------
// Дыхание в протоколе пропуска
// ---------------------------------------------------------------------------
function startGrounding() {
    // 3–5 циклов дыхания: вдох 4с — выдох 6с.
    var input = document.getElementById('groundingCycles');
    if (!input.reportValidity()) { input.focus(); return; }
    var cycles = Number(input.value);
    var step = 0;
    var total = cycles * 2; // вдох + выдох
    var label = document.getElementById('groundingLabel');
    var counter = document.getElementById('groundingTimer');

    if (window._groundingInterval) { clearInterval(window._groundingInterval); }
    var remaining = 4;
    label.textContent = 'Дышите в удобном ритме.';
    counter.textContent = 'Вдох 4с';
    window._groundingInterval = setInterval(function () {
        remaining -= 1;
        if (remaining <= 0) {
            step += 1;
            if (step >= total) {
                clearInterval(window._groundingInterval);
                label.textContent = 'Готово. Назовите следующее физическое действие и выполните его.';
                counter.textContent = '0:00';
                return;
            }
            if (step % 2 === 0) {
                remaining = 4;
                counter.textContent = 'Вдох 4с';
            } else {
                remaining = 6;
                counter.textContent = 'Выдох 6с';
            }
        } else {
            counter.textContent = '0:' + String(remaining).padStart(2, '0');
        }
    }, 1000);
}

// ---------------------------------------------------------------------------
// Простые графики (canvas), без внешних библиотек
// ---------------------------------------------------------------------------
function drawLineChart(canvasId, labels, series) {
    var canvas = document.getElementById(canvasId);
    if (!canvas) { return; }
    var ctx = canvas.getContext('2d');
    var css = getComputedStyle(document.body);
    var mutedColor = css.getPropertyValue('--muted').trim() || '#9aa4b1';
    var gridColor = css.getPropertyValue('--border').trim() || '#323942';

    var dpr = window.devicePixelRatio || 1;
    var width = canvas.parentElement.clientWidth || 640;
    var height = 260;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.height = height + 'px';
    ctx.scale(dpr, dpr);

    var pad = { top: 16, right: 16, bottom: 28, left: 40 };
    var plotW = width - pad.left - pad.right;
    var plotH = height - pad.top - pad.bottom;

    ctx.clearRect(0, 0, width, height);
    ctx.font = '12px sans-serif';
    ctx.strokeStyle = gridColor;
    ctx.fillStyle = mutedColor;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';

    // Оси Y: 0..5 или по данным.
    var maxVal = 5;
    series.forEach(function (s) {
        s.data.forEach(function (v) {
            if (typeof v === 'number' && v > maxVal) { maxVal = v; }
        });
    });
    if (maxVal < 5) { maxVal = 5; }

    for (var g = 0; g <= 5; g++) {
        var val = (maxVal / 5) * g;
        var y = pad.top + plotH - (val / maxVal) * plotH;
        ctx.beginPath();
        ctx.moveTo(pad.left, y);
        ctx.lineTo(width - pad.right, y);
        ctx.stroke();
        ctx.fillText(Math.round(val * 10) / 10, pad.left - 8, y);
    }

    // Метки по X.
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    var stepX = labels.length > 1 ? plotW / (labels.length - 1) : 0;
    var labelStep = Math.max(1, Math.ceil(45 / (stepX || 45)));
    labels.forEach(function (label, i) {
        if (i !== labels.length - 1 && (i % labelStep !== 0 || labels.length - 1 - i < labelStep)) { return; }
        var x = pad.left + (labels.length === 1 ? plotW / 2 : stepX * i);
        ctx.fillText(label, x, height - pad.bottom + 8);
    });

    // Серии.
    series.forEach(function (s) {
        ctx.strokeStyle = s.color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        var hasPrevious = false;
        s.data.forEach(function (v, i) {
            if (typeof v !== 'number') { hasPrevious = false; return; }
            var x = pad.left + (labels.length === 1 ? plotW / 2 : stepX * i);
            var y = pad.top + plotH - (v / maxVal) * plotH;
            if (hasPrevious) { ctx.lineTo(x, y); } else { ctx.moveTo(x, y); }
            hasPrevious = true;
        });
        ctx.stroke();
        // Точки.
        s.data.forEach(function (v, i) {
            if (typeof v !== 'number') { return; }
            var x = pad.left + (labels.length === 1 ? plotW / 2 : stepX * i);
            var y = pad.top + plotH - (v / maxVal) * plotH;
            ctx.fillStyle = s.color;
            ctx.beginPath();
            ctx.arc(x, y, 3, 0, Math.PI * 2);
            ctx.fill();
        });
    });
}

function drawBarChart(canvasId, labels, values) {
    var canvas = document.getElementById(canvasId);
    if (!canvas) { return; }
    var ctx = canvas.getContext('2d');
    var css = getComputedStyle(document.body);
    var mutedColor = css.getPropertyValue('--muted').trim() || '#9aa4b1';
    var gridColor = css.getPropertyValue('--border').trim() || '#323942';
    var accent = css.getPropertyValue('--accent').trim() || '#4f8cff';

    var dpr = window.devicePixelRatio || 1;
    var width = canvas.parentElement.clientWidth || 640;
    var height = 200;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.height = height + 'px';
    ctx.scale(dpr, dpr);

    var pad = { top: 16, right: 16, bottom: 28, left: 36 };
    var plotW = width - pad.left - pad.right;
    var plotH = height - pad.top - pad.bottom;
    var maxVal = Math.max.apply(null, values.concat([5]));

    ctx.clearRect(0, 0, width, height);
    ctx.font = '12px sans-serif';
    ctx.strokeStyle = gridColor;
    ctx.fillStyle = mutedColor;

    var barW = plotW / labels.length;
    values.forEach(function (v, i) {
        var h = (v / maxVal) * plotH;
        var x = pad.left + barW * i + barW * 0.2;
        var y = pad.top + plotH - h;
        ctx.fillStyle = accent;
        ctx.fillRect(x, y, barW * 0.6, h);
        ctx.textAlign = 'center';
        ctx.textBaseline = 'top';
        ctx.fillText(labels[i], pad.left + barW * i + barW / 2, height - pad.bottom + 8);
        ctx.textBaseline = 'bottom';
        ctx.fillText(String(v), pad.left + barW * i + barW / 2, y - 4);
    });
}

// Обновляем только расписание. Сервер отдаёт локальный кеш, не обращаясь к Google.
(function () {
    var schedule = document.querySelector('[data-schedule-url]');
    if (!schedule) { return; }
    var previous = schedule.innerHTML.trim();
    var loading = false;

    async function updateSchedule() {
        if (document.hidden || loading || schedule.contains(document.activeElement)) { return; }
        loading = true;
        try {
            var response = await fetch(schedule.dataset.scheduleUrl);
            if (!response.ok) { return; }
            var day = response.headers.get('X-Journal-Day');
            if (day && day !== schedule.dataset.journalDay) {
                window.location.reload();
                return;
            }
            var html = (await response.text()).trim();
            if (html !== previous && !schedule.contains(document.activeElement)) {
                schedule.innerHTML = html;
                previous = html;
            }
        } catch (error) {
            // Например, локальный сервер остановлен. Не скрываем последнее расписание.
        } finally {
            loading = false;
        }
    }

    window.setInterval(updateSchedule, 60 * 1000);
    document.addEventListener('visibilitychange', updateSchedule);
})();

// Проверка времени напоминаний (мягкое уведомление в интерфейсе).
function checkReminders() {
    var reminder = document.getElementById('reminderBanner');
    if (!reminder) { return; }
    var morning = reminder.getAttribute('data-morning');
    var evening = reminder.getAttribute('data-evening');
    var now = new Date();
    var hhmm = String(now.getHours()).padStart(2, '0') + ':' + String(now.getMinutes()).padStart(2, '0');
    if (hhmm === morning || hhmm === evening) {
        reminder.style.display = 'block';
    }
}

document.addEventListener('DOMContentLoaded', function () {
    checkReminders();
    window.setInterval(checkReminders, 15000);
    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) { checkReminders(); }
    });
});
