"""The log under the workspace in the centre column: esptool output
of the current job, coloured by level, with Expand and Log folder."""

import html

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from embr.i18n import tr
from embr.ui import icons
from embr.ui.theme import MONO_PX, Palette, mono_font
from embr.ui.widgets import button, small

LOG_HEIGHT = (100, 220)
"""min, default."""


class LogPanel(QWidget):
    expand_toggled = Signal(bool)
    """True: the log takes the whole centre column."""
    log_folder_clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._palette: Palette | None = None
        self._lines: list[tuple[str, str]] = []
        """Every line shown, with its level: coloured again when the theme changes."""
        self.expand = button(tr("Expand"), "ghost")
        self.log_folder = button(tr("Log folder"), "ghost")
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setFont(mono_font(MONO_PX))
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        head = QFrame()
        head.setObjectName("loghead")
        head.setFixedHeight(36)
        head_layout = QHBoxLayout(head)
        head_layout.setContentsMargins(12, 0, 8, 0)
        head_layout.setSpacing(2)
        caption = small(QLabel(tr("Log")))
        caption.setProperty("strong", "1")
        head_layout.addWidget(caption, 1)
        head_layout.addWidget(self.expand)
        head_layout.addWidget(self.log_folder)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(head)
        layout.addWidget(self.log, 1)
        self.setMinimumHeight(LOG_HEIGHT[0])
        self.expand.clicked.connect(self._toggle_expand)
        self.log_folder.clicked.connect(self.log_folder_clicked.emit)

    def apply_palette(self, p: Palette) -> None:
        """New colours, also for the lines already shown (the scroll position stays)."""
        self._palette = p
        self._paint_icons()
        if self._lines:
            bar = self.log.verticalScrollBar()
            at_end = bar.value() >= bar.maximum()
            scroll = bar.value()
            self.log.clear()
            self._append(self._lines)
            bar.setValue(bar.maximum() if at_end else scroll)

    def _paint_icons(self) -> None:
        p = self._palette
        if p is None:
            return
        expanded = self.expand.text() != tr("Expand")
        name = "minimize-2" if expanded else "maximize-2"
        self.expand.setIcon(icons.icon(name, p.fg_2, 14, hover_color=p.fg))
        self.log_folder.setIcon(icons.icon("folder-open", p.fg_2, 14, hover_color=p.fg))

    def clear_log(self) -> None:
        self.log.clear()
        self._lines.clear()

    def log_lines(self, lines: list[tuple[str, str]]) -> None:
        """(level, text): level info, note, warning, error, ok, dim."""
        self._lines += lines
        self._append(lines)
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _append(self, lines: list[tuple[str, str]]) -> None:
        p = self._palette
        colors = (
            {
                "note": p.log_note,
                "warning": p.log_warn,
                "error": p.log_error,
                "ok": p.log_ok,
                "dim": p.log_dim,
            }
            if p
            else {}
        )
        for level, text in lines:
            color = colors.get(level)
            body = html.escape(text)
            style = "white-space: pre-wrap;" + (f" color: {color};" if color else "")
            self.log.appendHtml(f'<span style="{style}">{body}</span>')

    def _toggle_expand(self) -> None:
        on = self.expand.text() == tr("Expand")
        self.expand.setText(tr("Restore") if on else tr("Expand"))
        self._paint_icons()
        self.expand_toggled.emit(on)
