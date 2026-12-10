# -*- coding: utf-8 -*-
"""Универсальный модальный диалог формы (Input / Select / Checkbox) для CRUD."""

from dataclasses import dataclass

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Input, Label, Select, Static


@dataclass
class FieldSpec:
    name: str
    label: str
    kind: str = "input"  # "input" | "select" | "checkbox"
    value: object = ""
    placeholder: str = ""
    options: list[tuple[str, str]] | None = None


class FormModal(ModalScreen[dict[str, object] | None]):
    """Возвращает словарь значений полей или None при отмене."""

    BINDINGS = [
        Binding("escape", "cancel", "Отмена"),
        Binding("ctrl+s", "submit", "Сохранить"),
    ]

    def __init__(self, title: str, fields: list[FieldSpec], submit_label: str = "Сохранить"):
        super().__init__()
        self.title_text = title
        self.fields = fields
        self.submit_label = submit_label

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal-card"):
            yield Static(self.title_text, classes="modal-title")
            with VerticalScroll():
                for f in self.fields:
                    fid = f"field-{f.name}"
                    if f.kind == "checkbox":
                        yield Checkbox(f.label, value=bool(f.value), id=fid)
                    elif f.kind == "select":
                        yield Label(f.label)
                        opts = f.options or []
                        val = str(f.value) if f.value is not None else Select.BLANK
                        valid_vals = {o[1] for o in opts}
                        if val not in valid_vals:
                            val = opts[0][1] if opts else Select.BLANK
                        yield Select(opts, value=val, allow_blank=False, id=fid)
                    else:
                        yield Label(f.label)
                        yield Input(
                            value="" if f.value is None else str(f.value),
                            placeholder=f.placeholder,
                            id=fid,
                        )
            with Horizontal(classes="modal-actions"):
                yield Button("Отмена [Esc]", id="form-cancel")
                yield Button(f"{self.submit_label} [Ctrl+S]", id="form-submit", classes="primary-btn")

    def on_mount(self) -> None:
        if self.fields:
            first_id = f"#field-{self.fields[0].name}"
            try:
                self.query_one(first_id).focus()
            except Exception:
                pass

    def _collect(self) -> dict[str, object]:
        result: dict[str, object] = {}
        for f in self.fields:
            fid = f"#field-{f.name}"
            if f.kind == "checkbox":
                result[f.name] = bool(self.query_one(fid, Checkbox).value)
            elif f.kind == "select":
                val = self.query_one(fid, Select).value
                result[f.name] = "" if val is Select.BLANK else str(val)
            else:
                result[f.name] = self.query_one(fid, Input).value
        return result

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "form-submit":
            self.dismiss(self._collect())
        else:
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        # Если в форме одно текстовое поле, Enter сразу сохраняет
        if len(self.fields) == 1:
            self.dismiss(self._collect())

    def action_submit(self) -> None:
        self.dismiss(self._collect())

    def action_cancel(self) -> None:
        self.dismiss(None)
