(() => {
    const $ = selector => document.querySelector(selector);
    const bed = $('#sleep-bed');
    if (bed) {
        const minutes = time => Number(time.slice(0, 2)) * 60 + Number(time.slice(3));
        const late = () => {
            if (bed.value && (minutes(bed.value) - minutes(bed.dataset.plan) + 2160) % 1440 - 720 > 30)
                $('#late-details').open = true;
        };
        bed.addEventListener('change', late);
        late();
        $('[data-wake-now]')?.addEventListener('click', () => {
            $('#sleep-wake').value = new Date().toTimeString().slice(0, 5);
            $('#sleep-date').value = $('#sleep-date').max;
            $('#sleep-sleepy').focus();
        });
    }
    const skip = $('[data-sleep-skip]');
    if (skip) {
        const reason = $('select[name=reason]');
        const update = () => { skip.hidden = reason.value !== 'Нет сил'; };
        reason.addEventListener('change', update);
        update();
    }
    const correction = $('[data-correction]');
    correction?.addEventListener('click', () => {
        const field = $('textarea[name=correction]');
        if (!field.value || confirm('Заменить текущую корректировку?')) field.value = correction.dataset.correction;
        field.focus();
    });
    const rest = $('[data-rest]');
    let timer;
    rest?.addEventListener('click', () => {
        if (timer) {
            clearInterval(timer);
            timer = null;
            rest.textContent = 'Таймер отдыха · 20 мин';
            return;
        }
        const end = Date.now() + 1200000;
        rest.textContent = 'Остановить · 20:00';
        timer = setInterval(() => {
            const seconds = Math.ceil((end - Date.now()) / 1000);
            if (seconds <= 0) {
                rest.click();
                alert('20 минут отдыха прошли.');
            } else rest.textContent = `Остановить · ${Math.floor(seconds/60)}:${String(seconds%60).padStart(2, '0')}`;
        }, 1000);
    });
    const banner = $('.sleep-banner');
    const notify = $('[data-sleep-notify]');
    const key = 'sleep.notify';
    if (notify && 'Notification' in window && window.isSecureContext) {
        const render = () => {
            notify.hidden = false;
            notify.textContent = (localStorage.getItem(key) ? 'Отключить' : 'Включить') + ' уведомления при открытом приложении';
        };
        render();
        notify.addEventListener('click', async () => {
            if (localStorage.getItem(key)) localStorage.removeItem(key);
            else if (await Notification.requestPermission() === 'granted') localStorage.setItem(key, 'yes');
            render();
        });
    }
    if (!banner) return;
    const tick = () => {
        const left = Math.ceil((Date.parse(banner.dataset.bed) - Date.now()) / 60000);
        banner.hidden = Date.now() < Date.parse(banner.dataset.start) || left < -180;
        if (banner.hidden) return;
        banner.querySelector('span').textContent = left > 0 ? `До отбоя ${left} мин` : 'Можно завершить день сейчас';
        if (!('Notification' in window) || Notification.permission !== 'granted' || !localStorage.getItem(key)) return;
        if (localStorage.getItem('sleep.sent') !== banner.dataset.bed) {
            localStorage.setItem('sleep.sent', banner.dataset.bed);
            try { new Notification('Пора завершить дела', {body: banner.textContent.trim(), tag: 'sleep'}); }
            catch { /* Встроенные браузеры могут поддерживать только баннер. */ }
        }
    };
    tick();
    setInterval(tick, 30000);
})();
