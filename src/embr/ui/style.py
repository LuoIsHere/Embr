"""The application style: Fusion with the check box drawn in the theme's colours.

The style sheet cannot draw a check mark without an image file, so the indicator of every
QCheckBox (and of check boxes in item views) is drawn here: a 16 px rounded square, the
accent fill with a white tick when checked, a sunken square when disabled. Rules in the
style sheet must not style ::indicator, or Qt draws it from the sheet instead of here.
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QProxyStyle, QStyle, QStyleOption, QWidget

from embr.ui.theme import LIGHT, R_SM, Palette

INDICATOR = 16


class EmbrStyle(QProxyStyle):
    def __init__(self) -> None:
        super().__init__("Fusion")
        self.palette_tokens: Palette = LIGHT

    def pixelMetric(
        self,
        metric: QStyle.PixelMetric,
        option: QStyleOption | None = None,
        widget: QWidget | None = None,
    ) -> int:
        if metric in (
            QStyle.PixelMetric.PM_IndicatorWidth,
            QStyle.PixelMetric.PM_IndicatorHeight,
        ):
            return INDICATOR
        return super().pixelMetric(metric, option, widget)

    def drawPrimitive(
        self,
        element: QStyle.PrimitiveElement,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        if element in (
            QStyle.PrimitiveElement.PE_IndicatorCheckBox,
            QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck,
        ):
            self._check_box(option, painter)
            return
        if element == QStyle.PrimitiveElement.PE_FrameFocusRect:
            return  # focus shows on the field's border (style sheet), not as a dotted frame
        super().drawPrimitive(element, option, painter, widget)

    def _check_box(self, option: QStyleOption, painter: QPainter) -> None:
        p = self.palette_tokens
        state = option.state  # pyright: ignore[reportAttributeAccessIssue]
        enabled = bool(state & QStyle.StateFlag.State_Enabled)
        checked = bool(state & QStyle.StateFlag.State_On)
        hover = bool(state & QStyle.StateFlag.State_MouseOver)
        rect = QRectF(option.rect)  # pyright: ignore[reportAttributeAccessIssue]
        side = min(rect.width(), rect.height(), INDICATOR)
        box = QRectF(0, 0, side, side)
        box.moveCenter(rect.center())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if checked:
            fill = p.accent_fill if enabled else p.disabled_fill
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(box, R_SM, R_SM)
            tick = QPainterPath()
            x, y, s = box.left(), box.top(), side / 16
            tick.moveTo(QPointF(x + 4 * s, y + 8.2 * s))
            tick.lineTo(QPointF(x + 6.8 * s, y + 11 * s))
            tick.lineTo(QPointF(x + 12 * s, y + 5.4 * s))
            color = p.accent_on if enabled else p.disabled_fg
            pen = QPen(QColor(color), 1.8 * s)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(tick)
        else:
            edge = p.fg_3 if hover and enabled else p.line_strong
            painter.setPen(QPen(QColor(edge if enabled else p.line), 1.5))
            painter.setBrush(QColor(p.content if enabled else p.sunken))
            painter.drawRoundedRect(box.adjusted(0.75, 0.75, -0.75, -0.75), R_SM, R_SM)
        painter.restore()
