# -*- coding: utf-8 -*-
"""Экран 15: Как работать (Методичка — 12 глав с оглавлением и переходами к разделам)."""

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from fckall.tui.views.base import BaseSectionView

GUIDE_CHAPTERS: list[tuple[str, str | None, str]] = [
    (
        "1. Как устроена система",
        "dashboard",
        "Журнал построен вокруг одного принципа: устойчивый ритм важнее всплесков энтузиазма.\n"
        "Вместо «идеальной недели» мы фиксируем факты ✔/✘, держим нагрузку ниже потолка и "
        "возвращаемся после каждого пропуска без чувства вины.\n\n"
        "Все данные хранятся локально в SQLite (WAL) и едины для веб-версии, macOS .app и TUI.",
    ),
    (
        "2. Цели и правило двух A",
        "goals",
        "Одновременно в фокусе не больше двух активных целей ранга A (приоритет).\n"
        "Ранг B — поддерживающая минимальная доза. Ранг C — сознательная пауза.\n\n"
        "Для каждой цели заполните:\n"
        "• Конкретный результат и срок\n"
        "• Ежедневный процесс и норму\n"
        "• Минимум на трудный день (выполняется даже при усталости)\n"
        "• Триггер запуска и недельную метрику.",
    ),
    (
        "3. Календарь-блоки и Google Calendar",
        "calendar",
        "Привычка без слота в расписании конкурирует со всеми делами дня.\n"
        "Создайте повторяющиеся недельные блоки (день, время, длительность, место, приоритет).\n\n"
        "При необходимости подключите секретную ссылку Google Calendar (iCal .ics) — "
        "приложение покажет конфликты между вашими блоками и внешними событиями.",
    ),
    (
        "4. Трекер привычек ✔/✘",
        "tracker",
        "Отмечайте привычку сразу после выполнения блока.\n"
        "• ✔ — норма или минимум выполнены.\n"
        "• ✘ — пропуск. Система требует указать причину (5 стандартных категорий), "
        "чтобы на недельном обзоре видеть реальное узкое место среды.",
    ),
    (
        "5. Планы «если — то»",
        "if_then",
        "Решения, принятые заранее в спокойном состоянии, работают надёжнее силы воли.\n"
        "Формат: «Если [конкретное препятствие], то [конкретное минимальное действие]».\n"
        "Привязывайте планы к привычкам, в которых чаще всего случаются сбои.",
    ),
    (
        "6. Стартовый ритуал и Режим сессии",
        "ritual",
        "Вход в работу — самая дорогая точка трения. Соберите короткую цепочку из 2–4 "
        "физических и подготовительных шагов (убрать телефон, открыть файл, поставить таймер).\n\n"
        "На экране «Сегодня» клавиша [s] запускает режим сессии с ритуалом и секундомером.",
    ),
    (
        "7. Протокол пропуска и дыхание 4с/6с",
        "skip_protocol",
        "Один пропуск — не провал. Провал начинается, когда пропуск вызывает вину и серию срывов.\n"
        "Порядок возврата:\n"
        "1. Зафиксировать пропуск и выбрать причину (система подскажет правку среды).\n"
        "2. Выполнить заземление: 4 цикла дыхания 4с вдох / 6с выдох (клавиша [b]).\n"
        "3. Выполнить минимум в ближайшем слоте в пределах 24 часов и отметить возврат.",
    ),
    (
        "8. Карточки Anki (SM-2)",
        "anki",
        "Используйте встроенный планировщик SM-2 для целей, связанных с запоминанием.\n"
        "• Поддерживается импорт колод .apkg, .colpkg и .anki2.\n"
        "• В режиме повторения: [Space] показать ответ, [1..4] оценка (Снова / Трудно / Хорошо / Легко).\n"
        "• Дневной лимит новых карточек защищает от лавины повторений.",
    ),
    (
        "9. Маркеры восстановления и стоп-сигналы",
        "markers",
        "Дисциплина без восстановления ведёт к выгоранию.\n"
        "Отмечайте сон (часы), пульс покоя и самочувствие (1–5).\n"
        "Автоматические стоп-сигналы срабатывают при сне < 6ч три дня подряд или "
        "устойчивом росте пульса покоя.",
    ),
    (
        "10. Энерго-аудит",
        "energy",
        "В течение 7 дней оценивайте энергию (1–5) утром, днём и вечером.\n"
        "Система выделит пиковые окна энергии — переносите туда самые сложные блоки ранга A.",
    ),
    (
        "11. Недельный обзор и Защитный контур",
        "weekly_review",
        "Раз в неделю открывайте «Недельный обзор»:\n"
        "• Проверьте % выполнения (ориентир ~80%), серии пропусков и время возврата.\n"
        "• Выберите ОДНУ правку среды на следующую неделю.\n"
        "В «Защитном контуре» зафиксируйте потолок часов, свободный день и пройдите тест "
        "из 5 признаков навязчивости.",
    ),
    (
        "12. План внедрения, Отчёт и Данные",
        "implementation",
        "Внедряйте систему поэтапно (Фазы 0–3): сначала подготовка и стабильный возврат, "
        "и только затем аккуратный рост нагрузки.\n\n"
        "• «Отчёт без оценки»: один сухой факт ✔/✘ в день.\n"
        "• «Импорт / экспорт»: резервные копии SQLite .db (Online Backup API) и Excel .xlsx.",
    ),
]


class GuideView(BaseSectionView):
    SECTION_ID = "guide"
    FOOTER_HINTS = [
        ("↑/↓", "Выбор главы"),
        ("Enter", "Открыть раздел"),
    ]

    def __init__(self):
        super().__init__()
        self._chapter_idx = 0

    def compose(self) -> ComposeResult:
        yield Static("КАК РАБОТАТЬ — МЕТОДИЧКА (12 ГЛАВ)", classes="section-header")
        with Horizontal(classes="two-col"):
            with Vertical(classes="col-left"):
                yield Static("Оглавление:", classes="panel-box-title")
                yield OptionList(id="guide-toc")
            with Vertical(classes="col-right"):
                yield Static("", id="guide-title", classes="panel-box-title")
                yield Static("", id="guide-body", classes="panel-box")
                yield Button("Перейти в связанный раздел [Enter]", id="guide-jump", classes="primary-btn")

    def on_mount(self) -> None:
        toc = self.query_one("#guide-toc", OptionList)
        for idx, (title, _, _) in enumerate(GUIDE_CHAPTERS):
            toc.add_option(Option(title, id=str(idx)))
        toc.highlighted = 0
        self._render_chapter(0)

    def _render_chapter(self, idx: int) -> None:
        if not (0 <= idx < len(GUIDE_CHAPTERS)):
            return
        self._chapter_idx = idx
        title, target, body = GUIDE_CHAPTERS[idx]
        self.query_one("#guide-title", Static).update(title)
        self.query_one("#guide-body", Static).update(body)
        btn = self.query_one("#guide-jump", Button)
        btn.styles.display = "block" if target else "none"

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "guide-toc" and event.option_id is not None:
            self._render_chapter(int(str(event.option_id)))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == "guide-toc":
            self._jump_to_target()

    def _jump_to_target(self) -> None:
        _, target, _ = GUIDE_CHAPTERS[self._chapter_idx]
        if target and hasattr(self.app, "switch_section"):
            self.app.switch_section(target)  # type: ignore[attr-defined]

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "guide-jump":
            self._jump_to_target()

    def handle_view_key(self, key: str) -> bool:
        toc = self.query_one("#guide-toc", OptionList)
        if key == "j":
            toc.action_cursor_down()
            return True
        if key == "k":
            toc.action_cursor_up()
            return True
        if key == "enter":
            self._jump_to_target()
            return True
        return False
