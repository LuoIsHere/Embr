"""How the window looks and where it was: theme, language, the window menu and the layout."""

from typing import TYPE_CHECKING

import esptool
from PySide6.QtCore import QLocale, QPoint, Qt
from PySide6.QtGui import (
    QActionGroup,
    QColor,
    QGuiApplication,
    QPalette,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMenu,
)

from embr.i18n import N_, SETTINGS_KEY, Language, current, effective, tr
from embr.ui import dialogs, effects, icons, motion
from embr.ui.adapters import settings as ui_settings
from embr.ui.adapters.scheme import SchemeWatcher
from embr.ui.adapters.settings import stored_language
from embr.ui.style import EmbrStyle
from embr.ui.theme import Palette, load_fonts, palette, style_sheet, ui_font

if TYPE_CHECKING:
    from embr.ui.window.main import EmbrWindow


def apply_theme(app: QApplication, p: Palette) -> None:
    """Colours of `p` for the whole application. The style and the fonts are set the first
    time only: setting them again re-polishes every widget, which a theme change does not
    need (it changes colours alone)."""
    style = app.style()
    if not isinstance(style, EmbrStyle):
        style = EmbrStyle()
        app.setStyle(style)
        load_fonts()
        app.setFont(ui_font())
    style.palette_tokens = p
    qp = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, p.content),
        (QPalette.ColorRole.Base, p.content),
        (QPalette.ColorRole.AlternateBase, p.chrome),
        (QPalette.ColorRole.Button, p.content),
        (QPalette.ColorRole.Text, p.fg),
        (QPalette.ColorRole.WindowText, p.fg),
        (QPalette.ColorRole.ButtonText, p.fg),
        (QPalette.ColorRole.PlaceholderText, p.fg_dis),
        (QPalette.ColorRole.Highlight, p.accent_soft),
        (QPalette.ColorRole.HighlightedText, p.fg),
        (QPalette.ColorRole.ToolTipBase, p.raised),
        (QPalette.ColorRole.ToolTipText, p.fg),
        (QPalette.ColorRole.Mid, p.line_strong),
        (QPalette.ColorRole.Midlight, p.line),
        (QPalette.ColorRole.Link, p.accent),
    ):
        qp.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        qp.setColor(QPalette.ColorGroup.Disabled, role, QColor(p.fg_dis))
    app.setPalette(qp)
    app.setStyleSheet(style_sheet(p))


THEMES = ("system", "light", "dark")
"""Theme menu choices; "system" follows Windows."""


THEME_LABELS = {"system": N_("System"), "light": N_("Light"), "dark": N_("Dark")}


LANGUAGE_LABELS = (
    (Language.SYSTEM, N_("System")),
    (Language.ENGLISH, "English"),
    (Language.ZH_CN, "简体中文"),
)
"""Language menu; each language is named in itself."""


class Appearance:
    """Theme, language and layout of the window, kept in settings.ini."""

    def __init__(self, window: "EmbrWindow") -> None:
        self._window = window
        settings = window.context.settings
        self._scheme = SchemeWatcher(window)
        self._theme = ui_settings.load_choice(settings, "theme", THEMES, "system")
        self._language = stored_language(settings)
        self._language_dialog: dialogs.Dialog | None = None
        self._force_scheme()
        self.palette = palette(self._dark())
        self._scheme.changed.connect(self._scheme_changed)

    def window_menu(self) -> None:
        menu = QMenu(self._window)
        menu.addAction(
            tr("Settings…"),
            self._settings,
        )
        menu.addAction(tr("Clean archive…"), self._window.library_actions.clean_archive)
        themes = menu.addMenu(tr("Theme"))
        group = QActionGroup(themes)
        for mode in THEMES:
            action = themes.addAction(tr(THEME_LABELS[mode]), lambda m=mode: self._set_theme(m))
            action.setCheckable(True)
            action.setChecked(mode == self._theme)
            group.addAction(action)
        languages = menu.addMenu(tr("Language"))
        language_group = QActionGroup(languages)
        for choice, text in LANGUAGE_LABELS:
            action = languages.addAction(tr(text), lambda c=choice: self._set_language(c))
            action.setCheckable(True)
            action.setChecked(choice == self._language)
            language_group.addAction(action)
        menu.addSeparator()
        menu.addAction(tr("Quick start guide"), self._window.open_guide)
        menu.addAction(tr("About Embr"), lambda: dialogs.about(self._window, esptool.__version__))
        button = self._window.topbar.menu_button
        menu.exec(button.mapToGlobal(QPoint(0, button.height() + 4)))

    def _settings(self) -> None:
        window = self._window
        dialogs.settings(window, window.context.paths, window.library)
        window.changed()  # the Versions tab shows the number of versions kept

    def expand_log(self, on: bool) -> None:
        """The log takes the whole centre column (the workspace above it is hidden)."""
        effects.fade_out(self._window.center_split, motion.BASE)
        self._window.workspace.setVisible(not on)
        if not on:
            self._window.center_split.fit()  # the window may have changed meanwhile

    def _scheme_changed(self, dark: bool) -> None:
        if self._theme == "system":
            self.palette = palette(dark)
            self.apply_palette()
            self._window.changed()

    def _force_scheme(self) -> None:
        """A chosen light or dark theme is also the application's colour scheme, so the
        system title bars of dialogs match it; "system" leaves the scheme to Windows."""
        scheme = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(
            self._theme, Qt.ColorScheme.Unknown
        )
        QGuiApplication.styleHints().setColorScheme(scheme)

    def _dark(self) -> bool:
        return self._scheme.dark if self._theme == "system" else self._theme == "dark"

    def _set_theme(self, mode: str) -> None:
        """System follows the Windows light / dark setting; the choice is kept in
        settings.ini."""
        self._theme = mode
        ui_settings.save_choice(self._window.context.settings, "theme", mode)
        effects.fade_out(self._window, motion.SLOW)
        self._force_scheme()
        self.palette = palette(self._dark())
        self.apply_palette()
        self._window.changed()

    def _set_language(self, choice: Language) -> None:
        """Store the choice; the interface changes after a restart. The
        dialog offers Restart, disabled while a job runs and enabled when it ends."""
        if choice == self._language:
            return
        self._language = choice
        settings = self._window.context.settings
        ui_settings.save_choice(settings, SETTINGS_KEY, choice.value)
        settings.save()
        if effective(choice, QLocale.system().uiLanguages()) == current():
            return
        dialog = dialogs.Dialog(self._window, tr("Language"), tr("Restart"), danger=False)
        dialog.cancel.setText(tr("Later"))
        dialog.text(tr("The new language is used after Embr restarts."))
        busy = dialog.text(
            tr("A job is running: the choice is saved; Restart becomes available when it ends.")
        )
        busy.setVisible(self._window.ops.busy)
        dialog.ok.setEnabled(not self._window.ops.busy)
        self._language_dialog = dialog
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            self._language_dialog = None
        if accepted and not self._window.ops.busy:
            self._window.restart_requested = True
            self._window.close()

    def apply_palette(self) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, self.palette)
        p = self.palette
        window = self._window
        window.topbar.apply_palette(p)
        window.cmdbar.apply_palette(p)
        window.header.apply_palette(p)
        window.firmware_view.apply_palette(p)
        window.empty_icon.set_icon(icons.icon("cpu", p.fg_dis, 32))
        window.columns.set_colors(
            {1: (p.chrome, p.content), 2: (p.content, p.content)}, p.line, p.line_strong
        )
        window.center_split.set_colors({1: (p.content, p.log_bg)}, p.line, p.line_strong)
        shadow = effects.css_color(p.scrim)
        shadow.setAlphaF(shadow.alphaF() / 2)  # the scrim of a dialog dims; this only lifts
        window.set_float_colors(p.line_strong, shadow)
        self._window.sidebar_panel.apply_palette(self.palette)
        self._window.connection.apply_palette(self.palette)
        self._window.log_panel.apply_palette(self.palette)

    def restore_layout(self) -> None:
        settings = self._window.context.settings
        self._window.place(ui_settings.load_bytes(settings, "window"))
        columns = ui_settings.load_ints(settings, "columns")
        if columns is not None and len(columns) == 3:
            self._window.columns.setSizes(columns)
        log = ui_settings.load_ints(settings, "log")
        if log is not None and len(log) == 2:
            self._window.center_split.set_log_height(log[1])
        window = self._window
        pinned = ui_settings.load_flag(settings, "sidebar_pinned", window.screen_fits_sidebar())
        window.restore_sidebar(
            pinned,
            ui_settings.load_flag(settings, "sidebar", True),
            columns[0] if columns is not None and len(columns) == 3 else None,
        )

    def allow_restart(self) -> None:
        """A job ended: an open language dialog may offer Restart now."""
        if self._language_dialog is not None:
            self._language_dialog.ok.setEnabled(True)
