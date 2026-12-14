"""Colour palettes and the application style sheet (dark by default, light optional)."""
from __future__ import annotations

PALETTES = {
    "dark": {"bg": "#14161b", "side": "#101216", "card": "#1c2027", "field": "#252a33", "border": "#2c323d",
             "text": "#e6e8ec", "muted": "#8d95a3", "accent": "#4c8dff", "accent_h": "#6aa0ff", "on_accent": "#ffffff",
             "ok": "#3ecf8e", "warn": "#f0b429", "bad": "#ef5b5b", "hover": "#232832"},
    "light": {"bg": "#f4f5f7", "side": "#eceef1", "card": "#ffffff", "field": "#f0f2f5", "border": "#d9dde3",
              "text": "#1c2027", "muted": "#667085", "accent": "#2f6fe4", "accent_h": "#4a83ee", "on_accent": "#ffffff",
              "ok": "#1a9f6b", "warn": "#b7791f", "bad": "#d64545", "hover": "#e4e7ec"},
}
_current = "dark"


def set_theme(name: str) -> None:
    global _current
    _current = name if name in PALETTES else "dark"


def color(key: str) -> str:
    return PALETTES[_current][key]


def stylesheet() -> str:
    c = PALETTES[_current]
    return f"""
* {{ font-family: "Segoe UI", "Inter", sans-serif; font-size: 13px; color: {c['text']}; }}
QWidget#Root, QStackedWidget, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {c['bg']}; }}
QWidget#Sidebar {{ background: {c['side']}; border-right: 1px solid {c['border']}; }}
QLabel#AppTitle {{ font-size: 15px; font-weight: 600; }}
QLabel#PageTitle {{ font-size: 20px; font-weight: 600; }}
QLabel#Muted, QLabel[muted="true"] {{ color: {c['muted']}; }}
QLabel#CardTitle {{ font-size: 14px; font-weight: 600; }}
QFrame#Card {{ background: {c['card']}; border: 1px solid {c['border']}; border-radius: 10px; }}
QFrame#Card QLabel {{ background: transparent; }}
QPushButton {{ background: {c['field']}; border: 1px solid {c['border']}; border-radius: 6px; padding: 6px 14px; }}
QPushButton:hover {{ background: {c['hover']}; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QPushButton[variant="primary"] {{ background: {c['accent']}; border-color: {c['accent']}; color: {c['on_accent']}; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {c['accent_h']}; }}
QPushButton[variant="primary"]:disabled {{ background: {c['field']}; color: {c['muted']}; border-color: {c['border']}; }}
QPushButton[variant="danger"] {{ color: {c['bad']}; }}
QPushButton#Nav {{ text-align: left; border: none; border-radius: 8px; padding: 9px 12px; background: transparent; }}
QPushButton#Nav:hover {{ background: {c['hover']}; }}
QPushButton#Nav:checked {{ background: {c['field']}; font-weight: 600; }}
QLineEdit, QComboBox, QSpinBox, QKeySequenceEdit {{ background: {c['field']}; border: 1px solid {c['border']}; border-radius: 6px; padding: 5px 8px; min-height: 20px; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QKeySequenceEdit:focus {{ border-color: {c['accent']}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {c['muted']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {c['card']}; border: 1px solid {c['border']}; selection-background-color: {c['accent']}; selection-color: {c['on_accent']}; outline: none; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {c['border']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {c['text']}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {c['muted']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QToolTip {{ background: {c['card']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px; }}
"""
