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

// Сворачивание бокового меню на десктопе: закрытое меню не занимает место.
(function () {
    var button = document.getElementById('sidebarToggle');
    if (!button) { return; }
    var KEY = 'fck.sidebar.collapsed';
    function apply(collapsed, persist) {
        document.body.classList.toggle('sidebar-collapsed', collapsed);
        button.setAttribute('aria-expanded', String(!collapsed));
        if (persist) {
            try { window.localStorage.setItem(KEY, collapsed ? '1' : '0'); } catch (err) { /* офлайн-режим */ }
        }
    }
    var stored = null;
    try { stored = window.localStorage.getItem(KEY); } catch (err) { stored = null; }
    apply(stored === '1', false);
    button.addEventListener('click', function () {
        apply(!document.body.classList.contains('sidebar-collapsed'), true);
    });
})();

(function () {
    var toggle = document.querySelector('.nav-toggle');
    if (!toggle) { return; }
    var header = toggle.parentElement;
    function setOpen(open) {
        header.classList.toggle('menu-open', open);
        document.body.classList.toggle('sidebar-open', open);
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
    header.parentElement.querySelectorAll('.sidebar a').forEach(function (link) {
        link.addEventListener('click', function () { setOpen(false); });
    });
    window.addEventListener('resize', function () {
        if (window.innerWidth > 820 && header.classList.contains('menu-open')) { setOpen(false); }
    });
    document.body.classList.add('nav-ready');
})();

// Мягкое появление верхней панели и подсветка текущего раздела в боковом меню.
(function () {
    var active = document.querySelector('.sidebar .nav-link.active');
    if (active && active.scrollIntoView) {
        var nav = document.getElementById('section-nav');
        if (nav && nav.scrollHeight > nav.clientHeight) {
            active.scrollIntoView({ block: 'nearest' });
        }
    }
    var topbar = document.querySelector('.topbar');
    if (!topbar) { return; }
    var lastY = window.scrollY;
    var ticking = false;
    window.addEventListener('scroll', function () {
        if (ticking) { return; }
        ticking = true;
        window.requestAnimationFrame(function () {
            var y = window.scrollY;
            var goingDown = y > lastY && y > 120;
            topbar.style.boxShadow = y > 4 ? '0 12px 30px -24px rgba(0, 0, 0, 0.8)' : 'none';
            topbar.style.transform = goingDown && window.innerWidth <= 820 ? 'translateY(-110%)' : 'translateY(0)';
            topbar.style.transition = 'transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.2s ease';
            lastY = y;
            ticking = false;
        });
    }, { passive: true });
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

    function openForButton(button, forceMiss) {
        if (save.disabled) { return; }
        cell = button;
        var titlePrefix = cell.dataset.habitName ? (cell.dataset.habitName + ' · ') :
            ((cell.dataset.mark === '' ? 'Поставить отметку' : 'Изменить отметку') + ' · ');
        document.getElementById('markModalTitle').textContent =
            titlePrefix + cell.dataset.date.slice(8) + '.' + cell.dataset.date.slice(5, 7);
        done.checked = forceMiss ? false : (cell.dataset.mark !== '0');
        missed.checked = !done.checked;
        reason.value = cell.dataset.reason || '';
        syncReason();
        modal.show(button);
    }

    document.querySelectorAll('.tracker-cell').forEach(function (button) {
        button.addEventListener('click', function () { openForButton(button, false); });
    });
    document.querySelectorAll('[data-mark-cell]').forEach(function (button) {
        button.addEventListener('click', function () { openForButton(button, true); });
    });

    // Быстрая отметка ✔ с главной страницы в 1 клик
    document.querySelectorAll('[data-quick-done]').forEach(function (button) {
        button.addEventListener('click', async function () {
            if (button.disabled) { return; }
            button.disabled = true;
            try {
                var response = await fetch(dialog.dataset.saveUrl, {
                    method: 'POST',
                    headers: csrfHeaders({ 'Content-Type': 'application/json' }),
                    body: JSON.stringify({
                        habit_id: Number(button.dataset.habitId),
                        date: button.dataset.date,
                        mark: 1,
                        reason: ''
                    })
                });
                var data = await response.json();
                if (!data.ok) { throw new Error(data.error || 'Ошибка сохранения.'); }
                window.location.reload();
            } catch (err) {
                window.alert(err.message || 'Не удалось сохранить отметку.');
                button.disabled = false;
            }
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
// Карточки: сеанс повторения по планировщику Anki
// ---------------------------------------------------------------------------
(function () {
    var session = document.querySelector('[data-anki-session]');
    if (!session) { return; }
    var cards = Array.prototype.slice.call(session.querySelectorAll('.study-card'));
    var done = session.querySelector('.study-done');
    var position = session.querySelector('[data-anki-position]');
    var stateLabel = session.querySelector('[data-anki-state]');
    var progress = session.querySelector('[data-anki-progress]');
    var total = cards.length;
    var index = 0;
    var busy = false;

    function current() { return cards[index] || null; }

    function stopAudio(card) {
        card.querySelectorAll('audio').forEach(function (audio) {
            audio.onended = null;
            audio.pause();
        });
    }

    function playSide(card, selector) {
        stopAudio(card);
        var clips = card.querySelectorAll(selector + ' audio');
        function play(i) {
            var clip = clips[i];
            if (!clip || card !== current()) { return; }
            clip.onended = function () {
                clip.onended = null;
                play(i + 1);
            };
            // Browsers may require the first play to come from the native controls.
            clip.play().catch(function (error) {
                if (error.name === 'NotSupportedError' && clip.onended) { clip.onended(); }
            });
        }
        play(0);
    }

    session.addEventListener('play', function (event) {
        if (!current()) { return; }
        current().querySelectorAll('audio').forEach(function (clip) {
            if (clip !== event.target) { clip.pause(); }
        });
    }, true);

    function reveal(card) {
        card.querySelector('.study-back').classList.remove('is-hidden');
        playSide(card, '.study-back');
        card.querySelector('[data-reveal]').classList.add('is-hidden');
        var first = card.querySelector('[data-rate]');
        if (first) { first.focus(); }
    }

    function show(next) {
        if (!next) {
            if (done) { done.classList.remove('is-hidden'); }
            if (progress) { progress.style.width = '100%'; }
            return;
        }
        next.classList.remove('is-hidden');
        playSide(next, '.anki-face-front');
        if (position) { position.textContent = String(index + 1); }
        if (stateLabel) { stateLabel.textContent = next.dataset.stateLabel || ''; }
        if (progress && total > 0) {
            progress.style.width = Math.min(100, Math.round((index / total) * 100)) + '%';
        }
    }

    var toast = document.getElementById('studyToast');
    var toastTimer = null;

    function showToast(text) {
        if (!toast || !text) { return; }
        toast.textContent = text;
        toast.classList.remove('is-hidden');
        if (toastTimer) { clearTimeout(toastTimer); }
        toastTimer = setTimeout(function () { toast.classList.add('is-hidden'); }, 2200);
    }

    function rate(card, rating) {
        if (busy) { return; }
        busy = true;
        var cardId = card.dataset.card;
        var body = new URLSearchParams();
        body.append('rating', rating);
        fetch('/anki/' + cardId + '/review', {
            method: 'POST',
            headers: csrfHeaders({ 'Content-Type': 'application/x-www-form-urlencoded' }),
            body: body.toString()
        }).then(function (response) { return response.json(); })
          .then(function (data) {
              if (!data.ok) { throw new Error(data.error || 'Не удалось сохранить ответ.'); }
              if (data.interval) { showToast('Сохранено · повтор через ' + data.interval); }
              stopAudio(card);
              card.remove();
              cards.splice(index, 1);
              show(current());
          })
          .catch(function (error) {
              window.alert(error instanceof SyntaxError
                  ? 'Не удалось сохранить ответ: сервер не ответил.'
                  : error.message);
          })
          .then(function () { busy = false; });
    }

    session.addEventListener('click', function (event) {
        var card = event.target.closest('.study-card');
        if (!card) { return; }
        if (event.target.closest('[data-reveal]')) { reveal(card); return; }
        var button = event.target.closest('[data-rate]');
        if (button) { rate(card, button.dataset.rate); }
    });

    document.addEventListener('keydown', function (event) {
        var card = current();
        if (!card || busy) { return; }
        if (event.target.matches('input, textarea, select, audio') || event.metaKey || event.ctrlKey) { return; }
        if (event.key === ' ' || event.key === 'Enter') {
            if (card.querySelector('.study-back').classList.contains('is-hidden')) {
                event.preventDefault();
                reveal(card);
            }
            return;
        }
        if (['1', '2', '3', '4'].indexOf(event.key) === -1) { return; }
        if (card.querySelector('.study-back').classList.contains('is-hidden')) { return; }
        event.preventDefault();
        rate(card, event.key);
    });

    show(current());
    cards.forEach(function (card) {
        if (card !== current()) { card.classList.add('is-hidden'); }
    });
})();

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

// ---------------------------------------------------------------------------
// Режим выполнения / Сессия на главной (без шума, с ритуалом и минимумом)
// ---------------------------------------------------------------------------
(function () {
    var modalEl = document.getElementById('sessionModal');
    if (!modalEl) { return; }
    var habitSelect = document.getElementById('sessionHabitSelect');
    var ritualSelect = document.getElementById('sessionRitualSelect');
    var ritualList = document.getElementById('sessionRitualList');
    var minText = document.getElementById('sessionMinText');
    var display = document.getElementById('sessionTimerDisplay');
    var startBtn = document.getElementById('sessionStartBtn');
    var resetBtn = document.getElementById('sessionResetBtn');
    var finishBtn = document.getElementById('sessionFinishBtn');
    var dataEl = document.getElementById('sessionRitualData');
    var ritualMap = {};
    try { ritualMap = dataEl ? JSON.parse(dataEl.textContent || '{}') : {}; } catch (e) { ritualMap = {}; }

    var seconds = 0;
    var timerId = null;

    function renderTime() {
        var mins = Math.floor(seconds / 60);
        var secs = seconds % 60;
        display.textContent = String(mins).padStart(2, '0') + ':' + String(secs).padStart(2, '0');
    }

    function stopTimer() {
        if (timerId) {
            clearInterval(timerId);
            timerId = null;
        }
        startBtn.textContent = seconds > 0 ? 'Продолжить' : 'Старт';
    }

    if (habitSelect && minText) {
        habitSelect.addEventListener('change', function () {
            var opt = habitSelect.options[habitSelect.selectedIndex];
            if (opt && opt.dataset.minimum) {
                minText.textContent = opt.dataset.minimum;
            }
        });
    }

    if (ritualSelect && ritualList) {
        ritualSelect.addEventListener('change', function () {
            var steps = ritualMap[ritualSelect.value] || [];
            ritualList.innerHTML = '';
            if (!steps.length) {
                ritualList.hidden = true;
                return;
            }
            steps.forEach(function (step) {
                var li = document.createElement('li');
                var cb = document.createElement('input');
                cb.type = 'checkbox';
                var span = document.createElement('span');
                span.textContent = step.text;
                li.appendChild(cb);
                li.appendChild(span);
                ritualList.appendChild(li);
            });
            ritualList.hidden = false;
        });
    }

    if (startBtn) {
        startBtn.addEventListener('click', function () {
            if (timerId) {
                stopTimer();
            } else {
                timerId = setInterval(function () {
                    seconds += 1;
                    renderTime();
                }, 1000);
                startBtn.textContent = 'Пауза';
            }
        });
    }

    if (resetBtn) {
        resetBtn.addEventListener('click', function () {
            stopTimer();
            seconds = 0;
            renderTime();
            startBtn.textContent = 'Старт';
        });
    }

    if (finishBtn && habitSelect) {
        finishBtn.addEventListener('click', async function () {
            var hid = Number(habitSelect.value);
            if (!hid) { return; }
            finishBtn.disabled = true;
            stopTimer();
            try {
                var response = await fetch('/tracker/mark', {
                    method: 'POST',
                    headers: csrfHeaders({ 'Content-Type': 'application/json' }),
                    body: JSON.stringify({
                        habit_id: hid,
                        date: finishBtn.dataset.date,
                        mark: 1,
                        reason: ''
                    })
                });
                var data = await response.json();
                if (!data.ok) { throw new Error(data.error || 'Не удалось сохранить.'); }
                window.location.reload();
            } catch (err) {
                window.alert(err.message || 'Не удалось сохранить отметку.');
                finishBtn.disabled = false;
            }
        });
    }

    modalEl.addEventListener('hidden.bs.modal', stopTimer);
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
