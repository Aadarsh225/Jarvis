"""JARVIS visual theme: dark background, cyan highlights."""

BG = "#04070d"
PANEL = "#0a1220"
PANEL_ALT = "#0d1828"
BORDER = "#12324a"
CYAN = "#00d8ff"
CYAN_DIM = "#0a7ea0"
TEXT = "#d7f3ff"
TEXT_DIM = "#6f93a8"
AMBER = "#ffb020"
RED = "#ff4d5e"
GREEN = "#2be38a"

FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"

STYLESHEET = f"""
QWidget {{
    background: {BG};
    color: {TEXT};
    font-family: "{FONT_FAMILY}";
    font-size: 10.5pt;
}}
QToolTip {{
    background: {PANEL_ALT}; color: {TEXT}; border: 1px solid {CYAN_DIM}; padding: 4px;
}}
#Panel {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 14px;
}}
#Title {{
    color: {CYAN};
    font-size: 17pt;
    font-weight: 600;
    letter-spacing: 6px;
    background: transparent;
}}
#Subtitle, #Clock, #VoiceStatus {{
    color: {TEXT_DIM};
    background: transparent;
}}
#Clock {{
    font-family: "{MONO_FAMILY}";
    font-size: 12pt;
    color: {TEXT};
}}
#ActivityLabel {{
    color: {CYAN};
    font-size: 11pt;
    letter-spacing: 4px;
    background: transparent;
}}
QLineEdit {{
    background: {PANEL_ALT};
    border: 1px solid {BORDER};
    border-radius: 10px;
    padding: 10px 14px;
    color: {TEXT};
    selection-background-color: {CYAN_DIM};
}}
QLineEdit:focus {{ border: 1px solid {CYAN}; }}
QPushButton {{
    background: {PANEL_ALT};
    border: 1px solid {CYAN_DIM};
    border-radius: 10px;
    padding: 9px 16px;
    color: {TEXT};
}}
QPushButton:hover {{ border-color: {CYAN}; color: {CYAN}; }}
QPushButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled {{ color: {TEXT_DIM}; border-color: {BORDER}; }}
QPushButton#MicButton {{
    border-radius: 26px;
    min-width: 52px; max-width: 52px; min-height: 52px; max-height: 52px;
    padding: 0; font-size: 18pt;
}}
QPushButton#MicButton[live="true"] {{
    background: #3a0d14; border: 2px solid {RED}; color: {RED};
}}
QPushButton#Primary {{
    background: {CYAN_DIM}; border-color: {CYAN}; color: #001018; font-weight: 600;
}}
QPushButton#Primary:hover {{ background: {CYAN}; color: #001018; }}
QPushButton#Danger {{
    background: #3a0d14; border-color: {RED}; color: #ffd6da; font-weight: 600;
}}
QPushButton#Danger:hover {{ background: {RED}; color: white; }}
QCheckBox {{ background: transparent; spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px; border: 1px solid {CYAN_DIM}; border-radius: 4px; background: {PANEL_ALT};
}}
QCheckBox::indicator:checked {{ background: {CYAN}; border-color: {CYAN}; }}
QCheckBox:disabled {{ color: {TEXT_DIM}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {CYAN_DIM}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 10px; top: -1px; background: {PANEL}; }}
QTabBar::tab {{
    background: transparent; color: {TEXT_DIM}; padding: 8px 18px; border: none;
}}
QTabBar::tab:selected {{ color: {CYAN}; border-bottom: 2px solid {CYAN}; }}
QListWidget {{ background: {PANEL_ALT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; }}
QDialog {{ background: {PANEL}; }}
QLabel {{ background: transparent; }}
"""
