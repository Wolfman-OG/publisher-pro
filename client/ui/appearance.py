"""How the app looks: theme, text size and table options (File > Preferences).

The choices are kept for each person who uses the computer, not in the company file.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from PySide6.QtCore import QEvent, QObject, QSettings
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QAbstractItemView, QApplication, QTableView

from shared import APP_ID

THEMES = [("system", "Same as this computer"), ("light", "Light"), ("dark", "Dark")]
TEXT_SIZES = [("small", "Small"), ("normal", "Normal"), ("large", "Large"), ("xlarge", "Extra large")]
SPACINGS = [("compact", "Compact"), ("normal", "Normal"), ("comfortable", "Comfortable")]
POINTS = {"small": -1, "normal": 0, "large": 2, "xlarge": 4}  # added to the computer's own text size
PADDING = {"compact": 4, "normal": 12, "comfortable": 20}  # row height beyond the text


@dataclass
class Appearance:
    theme: str = "system"
    text_size: str = "normal"
    spacing: str = "normal"
    stripes: bool = True
    grid: bool = True
    maximised: bool = False


def _settings() -> QSettings:
    return QSettings(APP_ID, "client")


def load() -> Appearance:
    s, d = _settings(), Appearance()

    def choice(name: str, options: list) -> str:
        value = str(s.value(f"appearance/{name}", getattr(d, name)))
        return value if value in dict(options) else getattr(d, name)

    def flag(name: str) -> bool:
        return str(s.value(f"appearance/{name}", getattr(d, name))).lower() in ("true", "1")

    return Appearance(choice("theme", THEMES), choice("text_size", TEXT_SIZES), choice("spacing", SPACINGS),
                      flag("stripes"), flag("grid"), flag("maximised"))


def save(prefs: Appearance) -> None:
    s = _settings()
    for name, value in asdict(prefs).items():
        s.setValue(f"appearance/{name}", value)


def _dark_palette() -> QPalette:
    p = QPalette()
    roles = {QPalette.Window: "#2b2d30", QPalette.WindowText: "#e6e6e6", QPalette.Base: "#1e1f22",
             QPalette.AlternateBase: "#26282b", QPalette.Text: "#e6e6e6", QPalette.Button: "#35373b",
             QPalette.ButtonText: "#e6e6e6", QPalette.ToolTipBase: "#35373b", QPalette.ToolTipText: "#e6e6e6",
             QPalette.PlaceholderText: "#8e9297", QPalette.Highlight: "#2f7d6a", QPalette.HighlightedText: "#ffffff",
             QPalette.Link: "#78aeed", QPalette.BrightText: "#ffffff", QPalette.Light: "#4a4d52",
             QPalette.Midlight: "#404246", QPalette.Mid: "#55585e", QPalette.Dark: "#17181a",
             QPalette.Shadow: "#000000"}
    for role, colour in roles.items():
        p.setColor(role, QColor(colour))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor("#777a7f"))
    return p


def _light_palette() -> QPalette:
    p = QPalette()
    roles = {QPalette.Window: "#f0f0f0", QPalette.WindowText: "#1c1c1c", QPalette.Base: "#ffffff",
             QPalette.AlternateBase: "#f5f7f7", QPalette.Text: "#1c1c1c", QPalette.Button: "#f0f0f0",
             QPalette.ButtonText: "#1c1c1c", QPalette.ToolTipBase: "#ffffe1", QPalette.ToolTipText: "#1c1c1c",
             QPalette.PlaceholderText: "#7a7f83", QPalette.Highlight: "#2f7d6a", QPalette.HighlightedText: "#ffffff",
             QPalette.Link: "#1a5fb4", QPalette.BrightText: "#ffffff", QPalette.Light: "#ffffff",
             QPalette.Midlight: "#e3e3e3", QPalette.Mid: "#b4b4b4", QPalette.Dark: "#9a9a9a",
             QPalette.Shadow: "#6a6a6a"}
    for role, colour in roles.items():
        p.setColor(role, QColor(colour))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor("#9a9a9a"))
    return p


class _Appearance(QObject):
    """Holds what the computer started with, and applies the table choices as each table appears."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.style_name = app.style().name()
        self.palette = QPalette(app.palette())
        self.font = QFont(app.font())
        self.prefs = Appearance()

    def apply(self, app: QApplication, prefs: Appearance) -> None:
        self.prefs = prefs
        if prefs.theme == "system":
            app.setStyle(self.style_name)
            app.setPalette(self.palette)
        else:
            app.setStyle("Fusion")  # the one style that follows our colours on every system
            app.setPalette(_dark_palette() if prefs.theme == "dark" else _light_palette())
        font = QFont(self.font)
        if font.pointSizeF() > 0:
            font.setPointSizeF(font.pointSizeF() + POINTS[prefs.text_size])
        app.setFont(font)
        for widget in app.allWidgets():
            if isinstance(widget, QTableView):
                self.style_table(widget)

    def style_table(self, table: QTableView) -> None:
        table.setAlternatingRowColors(self.prefs.stripes)
        table.setShowGrid(self.prefs.grid)
        # Tables you type into keep their own height, so the boxes in them aren't squashed.
        if table.editTriggers() == QAbstractItemView.NoEditTriggers:
            height = table.fontMetrics().height() + PADDING[self.prefs.spacing]
            table.verticalHeader().setMinimumSectionSize(height)
            table.verticalHeader().setDefaultSectionSize(height)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Show and isinstance(obj, QTableView):
            self.style_table(obj)
        return False


_current: _Appearance | None = None


def apply(app: QApplication, prefs: Appearance | None = None) -> None:
    """Apply the saved (or given) choices to the whole app. Call before the first window."""
    global _current
    if _current is None or _current.parent() is not app:
        _current = _Appearance(app)
        app.installEventFilter(_current)
    _current.apply(app, prefs or load())


def is_dark() -> bool:
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return False
    return app.palette().color(QPalette.Window).lightness() < 128


def colours() -> dict:
    """The colours used for warnings, totals and the like, readable on the current theme."""
    if is_dark():
        return {"RED": "#ff8a80", "GREEN": "#5fd0b0", "GREY": "#a7b0b3", "BLUE": "#82b7f5", "AMBER": "#e8ad52",
                "AMBER_BG": "#4a3c17", "SECTION_BG": "#23433b", "TOTAL_BG": "#2b5348"}
    return {"RED": "#b3261e", "GREEN": "#1f6f5c", "GREY": "#5f6b68", "BLUE": "#1a5fb4", "AMBER": "#8a5a00",
            "AMBER_BG": "#fff6dc", "SECTION_BG": "#e8f2ef", "TOTAL_BG": "#d4e8e2"}
