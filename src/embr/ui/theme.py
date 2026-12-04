"""Colour tokens, fonts, sizes and the application style sheet.

Three solid surfaces: `chrome` (title bar, sidebar, command bar: one frame around the
window), `content` (workspace and right panel) and `raised` (menus, dialogs, a dragged
row). The light theme uses slightly warm greys that go with the logo's Clay #C8582F; the
dark theme uses neutral near-black greys (R = G = B) and never a tinted grey, so no state
colour is mixed into a dark surface (it turns brown or muddy).
"""

from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

UI_FAMILIES = ["HarmonyOS Sans SC", "Segoe UI", "Segoe UI Variable", "Noto Sans CJK SC"]
"""HarmonyOS Sans SC is bundled (load_fonts()); the system fonts are the fallback."""
FONT_FILES = (
    "HarmonyOS_Sans_SC_Regular.ttf",
    "HarmonyOS_Sans_SC_Medium.ttf",
    "HarmonyOS_Sans_SC_Bold.ttf",
)
"""In embr/resources/fonts, unmodified, with LICENSE_Fonts (HarmonyOS Sans Fonts
License Agreement: no modification, no stand-alone redistribution, a notice in the
software, which About shows). All three register as the family "HarmonyOS Sans SC"; the
weight picks the file (400, 500, 700)."""
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "HarmonyOS Sans SC"]
"""The monospace fonts have no CJK glyphs: Chinese in paths, commands and the log falls
back to HarmonyOS Sans SC, not to whatever system font Windows picks."""
COPY_BUTTON_WIDTH = 72
"""Width of the command bar's Copy button. The style sheet gives it as min-width, which is
the content width: without the 8 px padding and the 1 px border on each side. A min-width
from the style sheet replaces the widget's own minimum width (setFixedWidth)."""
CELL_PAD_X = 6
"""Left and right padding of a workspace table cell (QTableView::item); it narrows the
cell widgets too."""

# ---- type scale (logical pixels) ----------------------------------------------------
TITLE_PX = 18
"""The firmware or project name in the workspace header (bold)."""
HEADING_PX = 15
BODY_PX = 13
"""The default; emphasis within it is medium (500)."""
SMALL_PX = 12
"""Notes, check details, table headers, the log."""
MICRO_PX = 11
"""Tags, section captions, a firmware row's second line (medium)."""
UI_PX = BODY_PX
MONO_PX = SMALL_PX
MEDIUM = 500
BOLD = 700

# ---- sizes ----------------------------------------------------------------------------
CONTROL_SM, CONTROL_MD, CONTROL_LG = 24, 30, 40
"""Heights: controls in a table row; buttons and fields; the Flash button."""
R_SM, R_MD, R_LG = 4, 6, 8
"""Corner radii: tags and checkboxes; buttons and fields; selections, menus, boxes."""
FORM_WIDTH = 640
"""Widest a form (Parameters, project page) gets; it stays on the left."""
RECORDS_WIDTH = 880
"""Widest the record list gets."""


@dataclass(frozen=True)
class Palette:
    chrome: str
    """Title bar, sidebar, command bar."""
    content: str
    """Workspace and right panel."""
    sunken: str
    """Field background, segmented control track, neutral tags."""
    onchrome: str
    """The search field on the sidebar."""
    raised: str
    """Menus, dialogs, the segmented control's thumb, a dragged row."""
    line: str
    """Separators."""
    line_strong: str
    """Control borders, the table header's rule."""
    fg: str
    fg_2: str
    fg_3: str
    fg_dis: str
    """Disabled text, a dimmed firmware row."""
    accent: str
    """Selection mark, links, focus."""
    accent_fill: str
    """Primary button."""
    accent_hover: str
    accent_pressed: str
    accent_on: str
    """Text on accent_fill."""
    accent_soft: str
    """Selected row, tinted button."""
    accent_soft_hover: str
    sel_inactive: str
    """Selected row while the window is not active."""
    hover: str
    pressed: str
    disabled_fill: str
    disabled_fg: str
    ok: str
    ok_soft: str
    warn: str
    warn_soft: str
    bad: str
    bad_soft: str
    bad_hover: str
    bad_on: str
    """Text on a bad (danger) fill."""
    scrim: str
    log_bg: str
    log_fg: str
    log_dim: str
    log_note: str
    log_warn: str
    log_error: str
    log_ok: str


LIGHT = Palette(
    chrome="#f4f3f1",
    content="#ffffff",
    sunken="#f0eeeb",
    onchrome="#e9e7e3",
    raised="#ffffff",
    line="#eceae6",
    line_strong="#dad7d2",
    fg="#1f1e1c",
    fg_2="#5e5b56",
    fg_3="#7d7973",
    fg_dis="#b3afa9",
    accent="#c8582f",
    accent_fill="#c2542b",
    accent_hover="#b44c25",
    accent_pressed="#a34420",
    accent_on="#ffffff",
    accent_soft="#f9e9e1",
    accent_soft_hover="#f4ddd1",
    sel_inactive="#e9e7e3",
    hover="#ebe9e5",
    pressed="#e2dfda",
    disabled_fill="#f0eeeb",
    disabled_fg="#b3afa9",
    ok="#2e8b57",
    ok_soft="#e3f3ea",
    warn="#a86a12",
    warn_soft="#fbf0d9",
    bad="#c4314b",
    bad_soft="#fbe4e8",
    bad_hover="#ae2a42",
    bad_on="#ffffff",
    scrim="rgba(0, 0, 0, 0.28)",
    log_bg="#f7f6f3",
    log_fg="#2b2a28",
    log_dim="#8b877f",
    log_note="#1f6fd0",
    log_warn="#9a6200",
    log_error="#c22f2f",
    log_ok="#1e7b48",
)

DARK = Palette(
    chrome="#111111",
    content="#181818",
    sunken="#0d0d0d",
    onchrome="#1e1e1e",
    raised="#232323",
    line="#242424",
    line_strong="#343434",
    fg="#ededed",
    fg_2="#a8a8a8",
    fg_3="#7c7c7c",
    fg_dis="#4e4e4e",
    accent="#e8703a",
    accent_fill="#e8703a",
    accent_hover="#f08048",
    accent_pressed="#d46431",
    accent_on="#111111",
    accent_soft="#2c2c2c",
    accent_soft_hover="#343434",
    sel_inactive="#222222",
    hover="#202020",
    pressed="#2a2a2a",
    disabled_fill="#232323",
    disabled_fg="#6e6e6e",
    ok="#5fc08a",
    ok_soft="#242424",
    warn="#dfae4f",
    warn_soft="#242424",
    bad="#f0627a",
    bad_soft="#242424",
    bad_hover="#f27a8e",
    bad_on="#111111",
    scrim="rgba(0, 0, 0, 0.6)",
    log_bg="#0c0c0c",
    log_fg="#d6d6d6",
    log_dim="#858585",
    log_note="#7fb7ff",
    log_warn="#ffc857",
    log_error="#ff7b7b",
    log_ok="#8fd19e",
)


def palette(dark: bool) -> Palette:
    return DARK if dark else LIGHT


def load_fonts() -> list[str]:
    """Register the bundled fonts once (needs a QGuiApplication); returns the families that
    were loaded. A file that cannot be loaded is skipped and the system fonts are used."""
    global _loaded
    if _loaded is None:
        found: list[str] = []
        folder = files("embr.resources").joinpath("fonts")
        for name in FONT_FILES:
            data = folder.joinpath(name).read_bytes()
            font_id = QFontDatabase.addApplicationFontFromData(data)
            if font_id >= 0:
                found += QFontDatabase.applicationFontFamilies(font_id)
        _loaded = sorted(set(found))
    return _loaded


_loaded: list[str] | None = None


def ui_font(px: int = BODY_PX, weight: int = 400) -> QFont:
    font = QFont()
    font.setFamilies(UI_FAMILIES)
    font.setPixelSize(px)
    font.setWeight(QFont.Weight(weight))
    # vertical hinting: stems and baselines snap to the pixel grid vertically, horizontal
    # advances stay fractional; full hinting rounds every Latin advance to whole pixels and
    # spreads small bold text such as a source tag; widgets with their own font-size
    # inherit it
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    return font


def caption_font() -> QFont:
    """A section caption (PROJECTS, STANDALONE FIRMWARE): micro, medium, a little letter
    spacing for the capitals (a style sheet cannot set letter spacing)."""
    font = ui_font(MICRO_PX, MEDIUM)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.4)
    return font


def mono_font(px: int = MONO_PX) -> QFont:
    font = QFont()
    font.setFamilies(MONO_FAMILIES)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPixelSize(px)
    font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    return font


def style_sheet(p: Palette) -> str:
    """The whole application's QSS. Widgets opt in with object names and the dynamic
    properties `kind` (buttons, edits), `tag` (status labels), `tone` (text colour), `size`
    (small text) and `dim` (a dimmed sidebar row)."""
    mono = ", ".join(f'"{f}"' for f in MONO_FAMILIES)
    # data text (paths, addresses, commands, MAC) uses the interface font too, whose digits
    # are tabular; only the log keeps a monospace font for esptool's aligned output
    data = ", ".join(f'"{f}"' for f in UI_FAMILIES)
    # the style sheet draws no arrow without an image (and the style is not asked to draw one)
    arrow = Path(str(files("embr.resources").joinpath("icons", "chevron-down.svg"))).as_posix()
    return f"""
* {{ outline: none; }}
QWidget {{ color: {p.fg}; }}
QMainWindow, QDialog, #window {{ background: {p.content}; }}
QToolTip {{ background: {p.raised}; color: {p.fg}; border: 1px solid {p.line_strong};
  padding: 4px 6px; font-size: {SMALL_PX}px; }}

/* ---- frame areas ---- */
#topbar, #cmdbar, #sidebar {{ background: {p.chrome}; }}
#right {{ background: {p.content}; }}
#center, #pane, #pane > QWidget {{ background: {p.content}; }}
#brand {{ font-weight: {MEDIUM}; }}
#brand[inactive="1"] {{ color: {p.fg_3}; }}
#section {{ border-bottom: 1px solid {p.line}; }}
#raction {{ border-top: 1px solid {p.line}; background: {p.content}; }}
#raction[scrolled="1"] {{ border-top-color: {p.line_strong}; }}
#loghead {{ background: {p.log_bg}; border-bottom: 1px solid {p.line}; }}

/* ---- text tones and sizes ---- */
QLabel[tone="2"] {{ color: {p.fg_2}; }}
QLabel[tone="3"] {{ color: {p.fg_3}; }}
QLabel[tone="bad"] {{ color: {p.bad}; }}
QLabel:disabled, QLabel[tone]:disabled {{ color: {p.fg_dis}; }}
QLabel[mono="1"] {{ font-family: {data}; font-size: {MONO_PX}px; }}
QWidget[size="small"] {{ font-size: {SMALL_PX}px; }}
QWidget[size="micro"] {{ font-size: {MICRO_PX}px; }}
QLabel[strong="1"] {{ font-weight: {MEDIUM}; }}
QLabel[heading="1"] {{ font-size: {TITLE_PX}px; font-weight: {BOLD}; }}
QLabel[title="1"] {{ font-size: {BODY_PX}px; font-weight: {MEDIUM}; }}
QLabel[group="1"] {{ color: {p.fg_3}; }}

/* ---- tags ---- */
QLabel[tag] {{ font-size: {MICRO_PX}px; font-weight: {MEDIUM}; padding: 0px 6px;
  border-radius: {R_SM}px; min-height: 20px; max-height: 20px; }}
QLabel[tag="ok"] {{ background: {p.ok_soft}; color: {p.ok}; }}
QLabel[tag="warn"] {{ background: {p.warn_soft}; color: {p.warn}; }}
QLabel[tag="bad"] {{ background: {p.bad_soft}; color: {p.bad}; }}
QLabel[tag="info"] {{ background: {p.accent_soft}; color: {p.accent}; }}
QLabel[tag="gray"] {{ background: {p.sunken}; color: {p.fg_2}; }}
QLabel[tag="na"] {{ background: {p.sunken}; color: {p.fg_3}; }}

/* ---- hints ---- */
QLabel[hint] {{ border-radius: {R_LG}px; font-size: {SMALL_PX}px; }}  /* margins: HintLabel */
QLabel[hint="warn"] {{ background: {p.warn_soft}; color: {p.warn}; }}
QLabel[hint="ok"] {{ background: {p.ok_soft}; color: {p.ok}; }}
#banner {{ background: {p.warn_soft}; border-radius: {R_LG}px; }}
#banner QLabel {{ color: {p.warn}; font-size: {SMALL_PX}px; }}
#banner QLabel#bannericon {{ background: transparent; }}
#checkrow[state="refuse"] {{ background: {p.bad_soft}; border-radius: {R_MD}px; }}

/* ---- buttons: secondary (plain), compact (ibtn), ghost, tinted, primary, danger ---- */
QPushButton {{ background: {p.content}; border: 1px solid {p.line_strong};
  border-radius: {R_MD}px; padding: 0px 12px; min-height: {CONTROL_MD - 2}px; color: {p.fg}; }}
QPushButton:hover {{ background: {p.hover}; }}
QPushButton:pressed {{ background: {p.pressed}; }}
QPushButton:disabled {{ color: {p.fg_dis}; border-color: {p.line}; }}
QPushButton[kind="ibtn"] {{ padding: 0px 10px; min-height: 24px; min-width: 12px; }}
QPushButton[kind="ghost"], QPushButton[kind="newbtn"] {{ background: transparent;
  border: 1px solid transparent; color: {p.fg_2}; padding: 0px 8px; min-height: 26px;
  min-width: 12px; }}
QPushButton[kind="ghost"]:hover, QPushButton[kind="newbtn"]:hover {{ background: {p.hover};
  color: {p.fg}; }}
QPushButton[kind="ghost"]:pressed, QPushButton[kind="newbtn"]:pressed {{
  background: {p.pressed}; }}
QPushButton[kind="ghost"]:disabled {{ background: transparent; color: {p.fg_dis}; }}
QPushButton[kind="newbtn"] {{ min-height: {CONTROL_MD - 2}px; text-align: left;
  padding-left: 10px; }}
QPushButton[kind="ghost"][copied="1"] {{ color: {p.ok}; }}
#cmdbar QPushButton[kind="ghost"] {{ min-width: {COPY_BUTTON_WIDTH - 2 * 8 - 2 * 1}px; }}
QPushButton[seg="left"] {{ border-top-right-radius: 0px; border-bottom-right-radius: 0px; }}
QPushButton[seg="right"] {{ border-top-left-radius: 0px; border-bottom-left-radius: 0px;
  border-left: none; }}
QPushButton[seg="right"]:checked {{ background: {p.accent_soft}; color: {p.accent}; }}
QPushButton[kind="tinted"] {{ background: {p.accent_soft}; border-color: {p.accent_soft};
  color: {p.accent}; font-weight: {MEDIUM}; }}
QPushButton[kind="tinted"]:hover {{ background: {p.accent_soft_hover};
  border-color: {p.accent_soft_hover}; }}
QPushButton[kind="tinted"]:pressed {{ background: {p.pressed}; border-color: {p.pressed}; }}
QPushButton[kind="tinted"]:disabled {{ background: {p.disabled_fill};
  border-color: {p.disabled_fill}; color: {p.disabled_fg}; }}
QPushButton[kind="primary"], QPushButton[kind="accent-small"] {{ background: {p.accent_fill};
  border-color: {p.accent_fill}; color: {p.accent_on}; font-weight: {MEDIUM}; }}
QPushButton[kind="primary"]:hover, QPushButton[kind="accent-small"]:hover {{
  background: {p.accent_hover}; border-color: {p.accent_hover}; }}
QPushButton[kind="primary"]:pressed, QPushButton[kind="accent-small"]:pressed {{
  background: {p.accent_pressed}; border-color: {p.accent_pressed}; }}
QPushButton[kind="primary"]:disabled, QPushButton[kind="accent-small"]:disabled,
QPushButton[kind="danger-small"]:disabled {{ background: {p.disabled_fill};
  border-color: {p.disabled_fill}; color: {p.disabled_fg}; }}
QPushButton[kind="primary"], QPushButton[kind="running"] {{ border-radius: {R_LG}px;
  min-height: {CONTROL_LG - 2}px; font-size: {BODY_PX}px; }}
QPushButton[kind="running"] {{ background: {p.fg}; border-color: {p.fg}; color: {p.content};
  font-weight: {MEDIUM}; }}
QPushButton[kind="running"]:hover {{ background: {p.fg_2}; border-color: {p.fg_2}; }}
QPushButton[kind="danger-small"] {{ background: {p.bad}; border-color: {p.bad};
  color: {p.bad_on}; font-weight: {MEDIUM}; }}
QPushButton[kind="danger-small"]:hover {{ background: {p.bad_hover}; border-color: {p.bad_hover}; }}
QLabel#flashtext {{ font-weight: {MEDIUM}; font-size: {BODY_PX}px; color: {p.accent_on};
  background: transparent; }}
QLabel#flashtext:disabled {{ color: {p.disabled_fg}; }}
QPushButton[kind="running"] QLabel#flashtext {{ color: {p.content}; }}
QLabel#keycap {{ background: transparent; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox[warn="1"] {{ color: {p.warn}; }}
QCheckBox:disabled {{ color: {p.fg_dis}; }}
QPushButton[kind="segment"] {{ background: transparent; border: none; color: {p.fg_2};
  padding: 0px 14px; min-height: {CONTROL_SM}px; border-radius: {R_MD}px; }}
QPushButton[kind="segment"]:hover {{ color: {p.fg}; background: transparent; }}
QPushButton[kind="segment"]:checked {{ color: {p.fg}; }}
QPushButton[kind="wc"], QPushButton[kind="wc-close"] {{ background: transparent; border: none;
  border-radius: 0px; min-width: 46px; max-width: 46px; padding: 0px; }}
QPushButton[kind="wc"]:hover {{ background: {p.hover}; }}
QPushButton[kind="wc-close"]:hover {{ background: #C42B1C; }}
QPushButton[kind="addrow"] {{ background: transparent; border: 1px solid transparent;
  color: {p.fg_2}; padding: 0px 8px; min-height: 26px; }}
QPushButton[kind="addrow"]:hover {{ background: {p.hover}; color: {p.fg}; }}
QPushButton[kind="addrow"]:disabled {{ background: transparent; color: {p.fg_dis}; }}

/* ---- inputs ---- */
QLineEdit, QPlainTextEdit[kind="notes"], QComboBox {{ background: {p.content};
  border: 1px solid {p.line_strong}; border-radius: {R_MD}px; padding: 0px 8px;
  min-height: {CONTROL_MD - 2}px;
  selection-background-color: {p.accent_soft}; selection-color: {p.fg}; }}
QLineEdit:hover, QComboBox:hover, QPlainTextEdit[kind="notes"]:hover {{
  border-color: {p.fg_3}; }}
QPlainTextEdit[kind="notes"] {{ padding: 6px 8px; font-size: {SMALL_PX}px; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit[kind="notes"]:focus {{
  border-color: {p.accent}; }}
QLineEdit:read-only, QPlainTextEdit[kind="notes"]:read-only {{ background: {p.sunken};
  border-color: {p.line}; color: {p.fg_2}; }}
QLineEdit[kind="search"] {{ background: {p.onchrome}; border: 1px solid {p.onchrome};
  border-radius: {R_LG}px; padding-left: 4px; }}
QLineEdit[kind="search"]:hover {{ border-color: {p.onchrome}; }}
QLineEdit[kind="search"]:focus {{ border-color: {p.accent}; }}
QLineEdit[kind="cell"] {{ background: transparent; border: 1px solid transparent;
  border-radius: {R_SM}px; padding: 0px 1px; min-height: {CONTROL_SM}px; }}
QLineEdit[kind="cell"]:hover {{ background: {p.sunken}; border-color: transparent; }}
QLineEdit[kind="cell"]:focus {{ background: {p.content}; border-color: {p.accent}; }}
QLineEdit[kind="cell"]:read-only {{ background: transparent; border-color: transparent; }}
QLineEdit[kind="cell"][mono="1"] {{ font-family: {data}; font-size: {MONO_PX}px; }}
QComboBox[kind="cell"] {{ padding: 0px 3px; min-height: {CONTROL_SM}px; border-radius: {R_SM}px; }}
QLineEdit[kind="mono"] {{ font-family: {data}; font-size: {MONO_PX}px; }}
QComboBox:disabled {{ color: {p.fg_2}; background: {p.sunken}; border-color: {p.line}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox::down-arrow {{ image: url({arrow}); width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ image: none; }}
QComboBox QAbstractItemView {{ background: {p.raised}; border: 1px solid {p.line_strong};
  selection-background-color: {p.hover}; selection-color: {p.fg}; padding: 4px; }}

/* ---- tree ---- */
#tree {{ background: transparent; border: none; }}
#tree::item {{ border-radius: {R_LG}px; padding: 0px; }}
#tree::item:hover {{ background: {p.hover}; }}
#tree::item:selected {{ background: {p.accent_soft}; color: {p.fg}; }}
#tree::item:selected:!active {{ background: {p.sel_inactive}; }}
#tree QWidget[dropping="1"] {{ border: 2px dashed {p.accent}; background: {p.accent_soft};
  border-radius: {R_LG}px; }}
#tree QLabel[dim="1"] {{ color: {p.fg_dis}; }}

/* ---- tables and lists ---- */
QTableView {{ background: {p.content}; border: none; gridline-color: transparent;
  selection-background-color: {p.accent_soft}; selection-color: {p.fg}; }}
QTableView::item {{ border-bottom: 1px solid {p.line}; padding: 0px {CELL_PAD_X}px; }}
QHeaderView::section {{ background: {p.content}; color: {p.fg_3}; border: none;
  border-bottom: 1px solid {p.line_strong}; padding: 0px 9px; min-height: 30px;
  font-size: {SMALL_PX}px; }}
#records QPushButton[kind="record"] {{ text-align: left; background: transparent; border: none;
  border-bottom: 1px solid {p.line}; border-radius: 0px; padding: 6px 4px; }}
#boxhead {{ font-weight: {MEDIUM}; padding: 0px 0px 6px 0px;
  border-bottom: 1px solid {p.line}; }}
#rec {{ border-bottom: 1px solid {p.line}; }}
#rec:hover {{ background: {p.hover}; }}

/* ---- progress and log ---- */
#log {{ background: {p.log_bg}; color: {p.log_fg}; border: none; font-family: {mono};
  font-size: {MONO_PX}px; padding: 6px 8px; selection-background-color: {p.accent_soft};
  selection-color: {p.log_fg}; }}
#cmdtext {{ color: {p.fg_2}; font-family: {data}; font-size: {MONO_PX}px; }}

/* ---- menus and dialogs ---- */
QMenu {{ background: {p.raised}; border: 1px solid {p.line_strong}; border-radius: {R_LG}px;
  padding: 4px; }}
QMenu::item {{ padding: 0px 28px 0px 12px; min-height: 30px; border-radius: {R_MD}px; }}
QMenu::item:selected {{ background: {p.hover}; color: {p.fg}; }}
QMenu::item:disabled {{ color: {p.fg_dis}; }}
QMenu::separator {{ height: 1px; background: {p.line}; margin: 4px 0px; }}
QLabel[menuitem="danger"] {{ color: {p.bad}; padding: 7px 28px 7px 12px;
  border-radius: {R_MD}px; }}
QLabel[menuitem="danger"]:hover {{ background: {p.hover}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0px; }}
QScrollBar::handle:vertical {{ background: {p.line_strong}; border-radius: 3px;
  min-height: 24px; margin: 1px; }}
QScrollBar::handle:vertical:hover {{ background: {p.fg_3}; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 0px; }}
QScrollBar::handle:horizontal {{ background: {p.line_strong}; border-radius: 3px;
  min-width: 24px; margin: 1px; }}
QScrollBar::handle:horizontal:hover {{ background: {p.fg_3}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""
