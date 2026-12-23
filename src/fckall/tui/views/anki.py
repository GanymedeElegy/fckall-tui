# -*- coding: utf-8 -*-
"""Экран 4: Карточки Anki (сеанс SM-2, управление колодами и карточками, импорт .apkg)."""

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Static

from fckall.core.anki_media import plain_text
from fckall.services import anki as anki_service
from fckall.services.errors import ServiceError
from fckall.tui.modals.confirm import ConfirmModal
from fckall.tui.modals.file_picker import FilePickerModal
from fckall.tui.modals.forms import FieldSpec, FormModal
from fckall.tui.views.base import BaseSectionView


class AnkiView(BaseSectionView):
    SECTION_ID = "anki"
    FOOTER_HINTS = [
        ("Space", "Ответ"),
        ("1-4", "Оценка"),
        ("v", "Режим"),
        ("a", "+Карта"),
        ("n", "+Колода"),
        ("i", "Импорт .apkg"),
    ]

    def __init__(self):
        super().__init__()
        self._deck_id: int | None = None
        self._mode: str = "study"  # "study" | "manage"
        self._show_answer: bool = False
        self._state: dict = {}
        self._decks: list = []
        self._cards: list = []

    def compose(self) -> ComposeResult:
        yield Static("", id="anki-header", classes="section-header")
        with Horizontal(classes="toolbar"):
            yield Button("Повторение / Колоды [v]", id="ak-mode", classes="primary-btn")
            yield Button("+ Карточка [a]", id="ak-add-card")
            yield Button("+ Колода [n]", id="ak-add-deck")
            yield Button("Лимит [l]", id="ak-limit")
            yield Button("Импорт .apkg [i]", id="ak-import")
            yield Button("Сброс [0]", id="ak-reset")
            yield Button("Удалить [d]", id="ak-del", classes="danger-btn")

        with Vertical(id="anki-study-pane"):
            yield Static("", id="anki-card-box", classes="panel-box")
            with Horizontal(classes="toolbar", id="anki-rating-bar"):
                yield Button("Показать ответ [Space]", id="ak-reveal", classes="primary-btn")
                yield Button("1 Снова", id="ak-r1", classes="danger-btn")
                yield Button("2 Трудно", id="ak-r2")
                yield Button("3 Хорошо", id="ak-r3", classes="primary-btn")
                yield Button("4 Легко", id="ak-r4")

        with Vertical(id="anki-manage-pane"):
            yield Static("Колоды (Enter — выбрать для повторения):", classes="panel-box-title")
            yield DataTable(id="anki-decks-table", cursor_type="row")
            yield Static("Карточки выбранной колоды:", classes="panel-box-title")
            yield DataTable(id="anki-cards-table", cursor_type="row")

    def on_mount(self) -> None:
        dt = self.query_one("#anki-decks-table", DataTable)
        dt.add_columns("Колода", "Всего", "Нов/день", "Готово")
        ct = self.query_one("#anki-cards-table", DataTable)
        ct.add_columns("ID", "Вопрос", "Ответ", "Интервал")
        self.refresh_data()

    def refresh_data(self) -> None:
        try:
            state = anki_service.get_anki_state(self._deck_id)
        except ServiceError:
            self._deck_id = None
            state = anki_service.get_anki_state(None)

        self._state = state
        self._decks = list(state["decks"])
        self._cards = list(anki_service.list_deck_cards(self._deck_id))

        deck_title = state["deck"]["name"] if state["deck"] else "Все колоды"
        mode_lbl = "ПОВТОРЕНИЕ SM-2" if self._mode == "study" else "КОЛОДЫ И КАРТОЧКИ"
        self.query_one("#anki-header", Static).update(
            f"ANKI: {mode_lbl}  {self.sym.sep}  {deck_title}  (к повторению: {state['due_count']}, всего: {state['total_cards']})"
        )

        study_pane = self.query_one("#anki-study-pane", Vertical)
        manage_pane = self.query_one("#anki-manage-pane", Vertical)

        if self._mode == "study":
            study_pane.styles.display = "block"
            manage_pane.styles.display = "none"
            self._render_study_card()
        else:
            study_pane.styles.display = "none"
            manage_pane.styles.display = "block"
            self._render_manage_tables()

    def _current_card(self):
        queue = self._state.get("queue", [])
        if not queue:
            return None
        card = queue[0]
        return {**card, 'question': plain_text(card['question']), 'answer': plain_text(card['answer'])}

    def _render_study_card(self) -> None:
        card = self._current_card()
        box = self.query_one("#anki-card-box", Static)
        reveal_btn = self.query_one("#ak-reveal", Button)
        rating_btns = [self.query_one(f"#ak-r{i}", Button) for i in range(1, 5)]

        if not card:
            box.update(
                "На сегодня очередь повторения пуста!\n\n"
                "Нажмите [a], чтобы добавить карточку, [i] для импорта .apkg или [v] для управления колодами."
            )
            reveal_btn.styles.display = "none"
            for b in rating_btns:
                b.styles.display = "none"
            return

        previews = card.get("previews", {})
        state_lbl = self._state["state_labels"].get(card.get("state", 0), "")
        if not self._show_answer:
            box.update(
                f"Состояние: {state_lbl}\n\n"
                f"ВОПРОС:\n{card['question']}\n\n"
                f"Нажмите [Space] или [Enter], чтобы показать ответ."
            )
            reveal_btn.styles.display = "block"
            for b in rating_btns:
                b.styles.display = "none"
        else:
            box.update(
                f"ВОПРОС:\n{card['question']}\n\n"
                f"{'-' * 40}\n"
                f"ОТВЕТ:\n{card['answer']}\n\n"
                f"Оцените ответ: [1] Снова ({previews.get(1, '')})  "
                f"[2] Трудно ({previews.get(2, '')})  "
                f"[3] Хорошо ({previews.get(3, '')})  "
                f"[4] Легко ({previews.get(4, '')})"
            )
            reveal_btn.styles.display = "none"
            for i, b in enumerate(rating_btns, start=1):
                b.label = f"{i} {self._state['rating_labels'][i]} ({previews.get(i, '')})"
                b.styles.display = "block"

    def _render_manage_tables(self) -> None:
        dt = self.query_one("#anki-decks-table", DataTable)
        prev_d = dt.cursor_row
        dt.clear()
        for d in self._decks:
            mark = "* " if d["id"] == self._deck_id else ""
            dt.add_row(
                f"{mark}{d['name']}",
                str(d["total"]),
                str(d["new_per_day"]),
                str(d["due_total"]),
            )
        if self._decks:
            dt.move_cursor(row=min(prev_d, len(self._decks) - 1))

        ct = self.query_one("#anki-cards-table", DataTable)
        prev_c = ct.cursor_row
        ct.clear()
        for c in self._cards:
            ct.add_row(
                str(c["id"]),
                plain_text(c["question"] or "").replace("\n", " ")[:34],
                plain_text(c["answer"] or "").replace("\n", " ")[:30],
                f"{c['interval_days']:.0f}д",
            )
        if self._cards:
            ct.move_cursor(row=min(prev_c, len(self._cards) - 1))

    def _rate_current(self, rating: int) -> None:
        card = self._current_card()
        if not card or not self._show_answer:
            return
        try:
            res = anki_service.review_card(card["id"], rating=rating)
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        self._show_answer = False
        self.notify_ok(f"Оценка {rating}: следующий показ через {res['label']}")
        self.refresh_data()
        self.sync_app_chrome()

    def _add_card(self) -> None:
        deck_opts = [(d["name"], str(d["id"])) for d in self._decks]
        if not deck_opts:
            deck_opts = [("Общая", "")]
        default_deck = str(self._deck_id) if self._deck_id else deck_opts[0][1]
        fields = [
            FieldSpec("deck_id", "Колода", kind="select", value=default_deck, options=deck_opts),
            FieldSpec("question", "Вопрос", placeholder="Что делает PRAGMA journal_mode=WAL?"),
            FieldSpec("answer", "Ответ", placeholder="Включает Write-Ahead Logging в SQLite"),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                did = int(str(data["deck_id"])) if data["deck_id"] else None
                anki_service.create_card(str(data["question"]), str(data["answer"]), deck_id=did)
            except (ValueError, ServiceError) as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Карточка добавлена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Новая карточка Anki", fields, "Добавить"), _on_submit)

    def _add_deck(self) -> None:
        fields = [
            FieldSpec("name", "Название колоды", placeholder="Например: Английский C1"),
            FieldSpec("new_per_day", "Новых карточек в день", value="20"),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                limit = int(str(data["new_per_day"]).strip() or "20")
                did = anki_service.create_deck(str(data["name"]), new_per_day=limit)
            except (ValueError, ServiceError) as exc:
                self.notify_err(str(exc))
                return
            self._deck_id = did
            self.notify_ok("Колода создана.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(FormModal("Новая колода Anki", fields, "Создать"), _on_submit)

    def _edit_deck_limit(self) -> None:
        target_deck = self._selected_deck()
        if not target_deck:
            self.notify_err("Нет выбранной колоды.")
            return
        fields = [
            FieldSpec("new_per_day", "Новых карточек в день (0–999)", value=str(target_deck["new_per_day"])),
            FieldSpec("reviews_per_day", "Повторений в день (0–9999)", value=str(target_deck.get("reviews_per_day", 200))),
        ]

        def _on_submit(data: dict | None) -> None:
            if not data:
                return
            try:
                anki_service.update_deck_settings(
                    target_deck["id"],
                    new_per_day=data["new_per_day"],
                    reviews_per_day=data["reviews_per_day"],
                )
            except ServiceError as exc:
                self.notify_err(str(exc))
                return
            self.notify_ok("Настройки колоды сохранены.")
            self.refresh_data()

        self.app.push_screen(FormModal(f"Лимиты колоды «{target_deck['name']}»", fields, "Сохранить"), _on_submit)

    def _selected_deck(self):
        if self._mode == "manage" and self._decks:
            dt = self.query_one("#anki-decks-table", DataTable)
            if 0 <= dt.cursor_row < len(self._decks):
                return self._decks[dt.cursor_row]
        if self._state.get("deck"):
            return self._state["deck"]
        return self._decks[0] if self._decks else None

    def _selected_card(self):
        if self._mode == "manage" and self._cards:
            ct = self.query_one("#anki-cards-table", DataTable)
            if 0 <= ct.cursor_row < len(self._cards):
                return self._cards[ct.cursor_row]
        return self._current_card()

    def _reset_selected_card(self) -> None:
        card = self._selected_card()
        if not card:
            self.notify_err("Нет выбранной карточки.")
            return
        try:
            anki_service.reset_card(card["id"])
        except ServiceError as exc:
            self.notify_err(str(exc))
            return
        self._show_answer = False
        self.notify_ok("Прогресс карточки сброшен.")
        self.refresh_data()
        self.sync_app_chrome()

    def _delete_selected(self) -> None:
        if self._mode == "manage" and self.focused is self.query_one("#anki-decks-table", DataTable):
            deck = self._selected_deck()
            if not deck:
                return

            def _on_del_deck(ok: bool) -> None:
                if not ok:
                    return
                anki_service.delete_deck(deck["id"])
                if self._deck_id == deck["id"]:
                    self._deck_id = None
                self.notify_ok("Колода удалена.")
                self.refresh_data()
                self.sync_app_chrome()

            self.app.push_screen(
                ConfirmModal("Удалить колоду", f"Удалить колоду «{deck['name']}» со всеми карточками?"),
                _on_del_deck,
            )
            return

        card = self._selected_card()
        if not card:
            return

        def _on_del_card(ok: bool) -> None:
            if not ok:
                return
            anki_service.delete_card(card["id"])
            self._show_answer = False
            self.notify_ok("Карточка удалена.")
            self.refresh_data()
            self.sync_app_chrome()

        self.app.push_screen(
            ConfirmModal("Удалить карточку", f"Удалить карточку «{card['question'][:50]}»?"),
            _on_del_card,
        )

    def _import_apkg(self) -> None:
        def _on_pick(path: str | None) -> None:
            if not path:
                return
            self._import_apkg_worker(path)

        self.app.push_screen(
            FilePickerModal("Импорт колоды Anki (.apkg / .colpkg / .anki2)", mode="open"),
            _on_pick,
        )

    @work(thread=True)
    def _import_apkg_worker(self, path: str) -> None:
        # Изолированное соединение SQLite внутри фонового потока
        try:
            res = anki_service.import_apkg_file(path)
            msg = f"Импортировано карточек: {res['added']} (пропущено повторов: {res['skipped']})."
            self.app.call_from_thread(self._after_import, True, msg, res.get("first_deck"))
        except (OSError, ServiceError) as exc:
            self.app.call_from_thread(self._after_import, False, str(exc), None)

    def _after_import(self, ok: bool, msg: str, deck_id: int | None) -> None:
        if ok:
            if deck_id:
                self._deck_id = deck_id
            self.notify_ok(msg)
        else:
            self.notify_err(msg)
        self.refresh_data()
        self.sync_app_chrome()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "anki-decks-table" and 0 <= event.cursor_row < len(self._decks):
            self._deck_id = self._decks[event.cursor_row]["id"]
            self._mode = "study"
            self._show_answer = False
            self.refresh_data()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "ak-mode":
            self._mode = "manage" if self._mode == "study" else "study"
            self._show_answer = False
            self.refresh_data()
        elif bid == "ak-add-card":
            self._add_card()
        elif bid == "ak-add-deck":
            self._add_deck()
        elif bid == "ak-limit":
            self._edit_deck_limit()
        elif bid == "ak-import":
            self._import_apkg()
        elif bid == "ak-reset":
            self._reset_selected_card()
        elif bid == "ak-del":
            self._delete_selected()
        elif bid == "ak-reveal":
            self._show_answer = True
            self._render_study_card()
        elif bid in ("ak-r1", "ak-r2", "ak-r3", "ak-r4"):
            self._rate_current(int(bid[-1]))

    def handle_view_key(self, key: str) -> bool:
        if key == "v":
            self._mode = "manage" if self._mode == "study" else "study"
            self._show_answer = False
            self.refresh_data()
            return True
        if key == "a":
            self._add_card()
            return True
        if key == "n":
            self._add_deck()
            return True
        if key == "l":
            self._edit_deck_limit()
            return True
        if key == "i":
            self._import_apkg()
            return True
        if key == "0":
            self._reset_selected_card()
            return True
        if key == "d":
            self._delete_selected()
            return True
        if self._mode == "study" and self._current_card():
            if key in ("space", "enter") and not self._show_answer:
                self._show_answer = True
                self._render_study_card()
                return True
            if self._show_answer and key in ("1", "2", "3", "4"):
                self._rate_current(int(key))
                return True
        return False
