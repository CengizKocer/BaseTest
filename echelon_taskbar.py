import os
import sys
import json
import random
import subprocess
import ctypes
import math
import winreg
import winsound
from datetime import datetime

from PySide6.QtCore import (
    Qt,
    QPoint,
    QRect,
    QEasingCurve,
    QPropertyAnimation,
    QParallelAnimationGroup,
    QFileInfo,
    QSize,
    QTimer,
    QUrl,
    Property,
    QEvent,
)
from PySide6.QtGui import (
    QIcon,
    QPainter,
    QColor,
    QLinearGradient,
    QCursor,
    QPixmap,
    QPainterPath,
    QPolygon,
    QDesktopServices,
    QFont,
    QImage,
)
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QHBoxLayout,
    QVBoxLayout,
    QPushButton,
    QLabel,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QMenu,
    QFileIconProvider,
    QDialog,
    QTextEdit,
)

CONFIG_FILE = "taskbar_config.json"

SHELL_ICONS_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Shell Icons"
SHELL_ICONS_VALUE = "29"
BLANK_ICON_PATH = r"C:\Windows\blank.ico"  # transparent icon used to hide shortcut arrows

BASE_FONT_FAMILY_CSS = "Segoe UI, 'SF Pro Text', 'SF Pro Display', -apple-system, system-ui, sans-serif"


# ---------- optional: pywin32 taskbar hide/show ----------

try:
    import win32gui
    import win32con

    def _get_taskbar_handles():
        handles = []
        main = win32gui.FindWindow("Shell_TrayWnd", None)
        if main:
            handles.append(main)

        def enum_proc(hwnd, _):
            if win32gui.GetClassName(hwnd) == "Shell_SecondaryTrayWnd":
                handles.append(hwnd)
            return True

        win32gui.EnumWindows(enum_proc, None)
        return handles

    def hide_all_taskbars():
        try:
            for hwnd in _get_taskbar_handles():
                win32gui.ShowWindow(hwnd, win32con.SW_HIDE)
                win32gui.SetWindowPos(
                    hwnd,
                    win32con.HWND_TOPMOST,
                    0,
                    0,
                    0,
                    0,
                    win32con.SWP_HIDEWINDOW
                    | win32con.SWP_NOMOVE
                    | win32con.SWP_NOSIZE,
                )
        except Exception:
            pass

    def show_all_taskbars():
        try:
            for hwnd in _get_taskbar_handles():
                win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
                win32gui.SetWindowPos(
                    hwnd,
                    win32con.HWND_BOTTOM,
                    0,
                    0,
                    0,
                    0,
                    win32con.SWP_SHOWWINDOW
                    | win32con.SWP_NOMOVE
                    | win32con.SWP_NOSIZE,
                )
        except Exception:
            pass

except ImportError:
    def hide_all_taskbars():
        pass

    def show_all_taskbars():
        pass


# ---------- helpers ----------

def resource_path(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def get_accent_and_theme():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\DWM",
        ) as k:
            v, _ = winreg.QueryValueEx(k, "AccentColor")
            r_, g_, b_ = v & 255, (v >> 8) & 255, (v >> 16) & 255
            accent = QColor(r_, g_, b_)
    except Exception:
        accent = QColor(0, 120, 215)

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as k:
            dark = winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except Exception:
        dark = False

    return accent, dark


def open_settings_uri(uri: str):
    try:
        subprocess.Popen(["start", uri], shell=True)
    except Exception:
        pass


def launch_executable(path: str):
    if not path:
        return
    try:
        os.startfile(path)
    except Exception:
        pass


def trigger_start_menu():
    user32 = ctypes.windll.user32
    VK_LWIN = 0x5B
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(VK_LWIN, 0, 0, 0)
    user32.keybd_event(VK_LWIN, 0, KEYEVENTF_KEYUP, 0)


def run_admin_cmd(cmd: str, title: str):
    try:
        inner = cmd.replace('"', '\\"')
        ps = (
            'powershell -Command '
            f'Start-Process cmd.exe -ArgumentList \'/k title {title} ^& {inner}\' -Verb RunAs'
        )
        subprocess.Popen(ps, shell=True)
    except Exception:
        pass


def restart_explorer():
    try:
        subprocess.run(
            "taskkill /F /IM explorer.exe",
            shell=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass
    try:
        subprocess.Popen(
            "explorer.exe",
            shell=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def configure_shortcut_arrow():
    """Try to hide shortcut arrows (HKLM\Shell Icons\29)."""
    if not os.path.exists(BLANK_ICON_PATH):
        return
    try:
        with winreg.CreateKey(winreg.HKEY_LOCAL_MACHINE, SHELL_ICONS_KEY) as key:
            winreg.SetValueEx(
                key,
                SHELL_ICONS_VALUE,
                0,
                winreg.REG_SZ,
                BLANK_ICON_PATH,
            )
        restart_explorer()
    except PermissionError:
        pass
    except Exception:
        pass


def restore_shortcut_arrow():
    """Try to remove Shell Icons\29 override on exit."""
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            SHELL_ICONS_KEY,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            try:
                winreg.DeleteValue(key, SHELL_ICONS_VALUE)
            except FileNotFoundError:
                return
        restart_explorer()
    except (PermissionError, FileNotFoundError):
        pass
    except Exception:
        pass


# ---------- Hover Bubble (premium gradient, icon-color aware) ----------

class HoverBubble(QWidget):
    def __init__(self, accent: QColor):
        super().__init__(None)
        self.accent = accent
        self._text = ""
        self._above = True
        self._gradient_pos = 0.0
        self.setWindowFlags(
            Qt.ToolTip | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._fade_anim = None
        self._grad_anim = None

    def get_gradient_pos(self):
        return self._gradient_pos

    def set_gradient_pos(self, v):
        self._gradient_pos = v
        self.update()

    gradientPos = Property(float, get_gradient_pos, set_gradient_pos)

    def show_bubble(self, center_global: QPoint, text: str, color: QColor = None):
        if not text:
            return

        if color is not None:
            self.accent = QColor(color)

        self._text = text

        fm = self.fontMetrics()
        pad_x, pad_y = 12, 6
        arrow_h = 6
        text_w = fm.horizontalAdvance(text)
        bubble_w = text_w + pad_x * 2
        bubble_h = fm.height() + pad_y * 2
        total_h = bubble_h + arrow_h

        x = center_global.x() - bubble_w // 2
        y_above = center_global.y() - total_h - 8

        if y_above < 0:
            self._above = False
            y = center_global.y() + 8
        else:
            self._above = True
            y = y_above

        self.setGeometry(x, y, bubble_w, total_h)

        # Fade in
        if self._fade_anim:
            self._fade_anim.stop()
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()

        fade = QPropertyAnimation(self, b"windowOpacity")
        fade.setDuration(120)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)
        fade.start()
        self._fade_anim = fade

        # Animated gradient "bubble" sweep
        if self._grad_anim:
            self._grad_anim.stop()
        self._grad_anim = QPropertyAnimation(self, b"gradientPos")
        self._grad_anim.setDuration(600)
        self._grad_anim.setStartValue(0.0)
        self._grad_anim.setEndValue(1.0)
        self._grad_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._grad_anim.start()

    def hide_bubble(self):
        if not self.isVisible():
            return
        if self._fade_anim:
            self._fade_anim.stop()
        fade = QPropertyAnimation(self, b"windowOpacity")
        fade.setDuration(90)
        fade.setStartValue(self.windowOpacity())
        fade.setEndValue(0.0)
        fade.setEasingCurve(QEasingCurve.InCubic)

        def done():
            self.hide()
            self._text = ""

        fade.finished.connect(done)
        fade.start()
        self._fade_anim = fade

    def paintEvent(self, event):
        if not self._text:
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect()
        w, h = rect.width(), rect.height()
        arrow_h = 6
        radius = 9

        c = self.accent
        accent_soft = QColor(c.red(), c.green(), c.blue(), 150)
        accent_strong = QColor(c.red(), c.green(), c.blue(), 255)

        grad = QLinearGradient(0, 0, w, h)
        sweep_x = self._gradient_pos
        grad.setColorAt(0.0, QColor(8, 12, 24, 235))
        grad.setColorAt(max(0.0, sweep_x - 0.15), QColor(8, 12, 24, 240))
        grad.setColorAt(sweep_x, accent_soft)
        grad.setColorAt(min(1.0, sweep_x + 0.2), accent_strong)
        grad.setColorAt(1.0, QColor(8, 12, 24, 235))

        border = QColor(255, 255, 255, 40)

        if self._above:
            bubble_rect = QRect(0, 0, w, h - arrow_h)
            path = QPainterPath()
            path.addRoundedRect(bubble_rect, radius, radius)
            p.fillPath(path, grad)
            p.setPen(border)
            p.drawPath(path)

            cx = w // 2
            base_y = bubble_rect.bottom()
            pts = [
                QPoint(cx - 7, base_y),
                QPoint(cx + 7, base_y),
                QPoint(cx, base_y + arrow_h),
            ]
            p.setBrush(QColor(8, 12, 24, 235))
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygon(pts))

            p.setPen(QColor(255, 255, 255, 240))
            fm = self.fontMetrics()
            text_rect = bubble_rect.adjusted(10, 0, -10, 0)
            text_y = (
                bubble_rect.y()
                + (bubble_rect.height() + fm.ascent() - fm.descent()) // 2
            )
            p.drawText(text_rect.x(), text_y, self._text)
        else:
            bubble_rect = QRect(0, arrow_h, w, h - arrow_h)
            path = QPainterPath()
            path.addRoundedRect(bubble_rect, radius, radius)
            p.fillPath(path, grad)
            p.setPen(border)
            p.drawPath(path)

            cx = w // 2
            pts = [
                QPoint(cx, 0),
                QPoint(cx - 7, arrow_h),
                QPoint(cx + 7, arrow_h),
            ]
            p.setBrush(QColor(8, 12, 24, 235))
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygon(pts))

            p.setPen(QColor(255, 255, 255, 240))
            fm = self.fontMetrics()
            text_rect = bubble_rect.adjusted(10, 0, -10, 0)
            text_y = (
                bubble_rect.y()
                + (bubble_rect.height() + fm.ascent() - fm.descent()) // 2
            )
            p.drawText(text_rect.x(), text_y, self._text)


# ---------- Fusion Animator ----------

class FusionAnimator(QWidget):
    def __init__(self, parent, accent: QColor):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.accent = accent
        self.setVisible(False)

        sound_path = resource_path("cengo.wav")
        self.sound_path = sound_path if os.path.isfile(sound_path) else None

    def play_widgets(self, src: QWidget, dst: QWidget, on_finished):
        parent = self.parent()
        if not parent:
            if on_finished:
                on_finished()
            return

        self.setGeometry(parent.rect())
        self.raise_()
        self.show()

        src_c = self.mapFromGlobal(src.mapToGlobal(src.rect().center()))
        dst_c = self.mapFromGlobal(dst.mapToGlobal(dst.rect().center()))

        size = 18
        circle = QLabel(self)
        circle.resize(size, size)
        circle.setStyleSheet(
            f"""
            background-color: rgba({self.accent.red()},{self.accent.green()},{self.accent.blue()},230);
            border-radius: 9px;
            """
        )
        start = src_c - QPoint(size // 2, size // 2)
        end = dst_c - QPoint(4, 4)
        circle.move(start)
        circle.show()

        anim_pos = QPropertyAnimation(circle, b"pos")
        anim_pos.setDuration(320)
        anim_pos.setStartValue(start)
        anim_pos.setEndValue(end)
        anim_pos.setEasingCurve(QEasingCurve.InOutCubic)

        anim_geo = QPropertyAnimation(circle, b"geometry")
        anim_geo.setDuration(320)
        anim_geo.setStartValue(QRect(start, QSize(size, size)))
        anim_geo.setEndValue(QRect(end, QSize(8, 8)))
        anim_geo.setEasingCurve(QEasingCurve.InCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(anim_pos)
        group.addAnimation(anim_geo)

        def finish():
            circle.hide()
            self._confetti(dst_c)
            if self.sound_path:
                winsound.PlaySound(
                    self.sound_path,
                    winsound.SND_FILENAME | winsound.SND_ASYNC,
                )
            if on_finished:
                on_finished()
            QTimer.singleShot(200, self.hide)

        group.finished.connect(finish)
        group.start(QParallelAnimationGroup.DeleteWhenStopped)

    def _confetti(self, center: QPoint):
        for _ in range(12):
            size = random.randint(3, 6)
            dot = QLabel(self)
            dot.resize(size, size)
            col = QColor(
                random.randint(200, 255),
                random.randint(200, 255),
                random.randint(200, 255),
            )
            dot.setStyleSheet(
                f"""
                background-color: rgba({col.red()},{col.green()},{col.blue()},255);
                border-radius:{size//2}px;
                """
            )
            dot.move(center - QPoint(size // 2, size // 2))
            dot.show()

            dx = random.randint(-32, 32)
            dy = random.randint(-24, -4)
            end = dot.pos() + QPoint(dx, dy)

            anim = QPropertyAnimation(dot, b"pos", dot)
            anim.setDuration(220)
            anim.setStartValue(dot.pos())
            anim.setEndValue(end)
            anim.setEasingCurve(QEasingCurve.OutCubic)

            def cleanup(lbl=dot):
                lbl.hide()
                lbl.deleteLater()

            anim.finished.connect(cleanup)
            anim.start()


# ---------- Slim Slider (with subtle animated thumb / brightness) ----------

class SlimSlider(QWidget):
    def __init__(self, accent: QColor, initial=50, label_left: str = "", label_right: str = ""):
        super().__init__()
        self.accent = accent
        self._value = initial
        self.setFixedHeight(26)
        self.setMinimumWidth(160)
        self._anim = None
        self.label_left = label_left
        self.label_right = label_right

        self._pulse = 0.0
        self._pulse_timer = QTimer(self)
        self._pulse_timer.timeout.connect(self._on_pulse)
        self._pulse_timer.start(80)

    def _on_pulse(self):
        self._pulse = (self._pulse + 0.12) % (2 * math.pi)
        self.update()

    def sizeHint(self):
        return QSize(200, 26)

    def get_value(self):
        return self._value

    def set_value(self, v):
        v = max(0, min(100, int(v)))
        if v == self._value:
            return
        self._value = v
        self.update()
        self.valueChanged(v)

    value = Property(int, get_value, set_value)

    def animate_to(self, v):
        v = max(0, min(100, int(v)))
        if self._anim:
            self._anim.stop()
        self._anim = QPropertyAnimation(self, b"value")
        self._anim.setDuration(140)
        self._anim.setStartValue(self._value)
        self._anim.setEndValue(v)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.start()

    def valueChanged(self, v):
        pass

    def _set_from_pos(self, x):
        margin = 18
        track_w = max(10, self.width() - margin * 2)
        rel = (x - margin) / float(track_w)
        self.animate_to(rel * 100)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._set_from_pos(e.position().x())
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._set_from_pos(e.position().x())
        super().mouseMoveEvent(e)

    def wheelEvent(self, e):
        delta = e.angleDelta().y() / 120
        self.animate_to(self._value + delta * 5)

    def _paint_brightness_icons(self, p: QPainter, w: int, h: int):
        cx_left = 10
        cy = h // 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(180, 190, 255, 220))
        p.drawEllipse(cx_left - 5, cy - 5, 10, 10)
        p.setBrush(QColor(6, 8, 18, 255))
        p.drawEllipse(cx_left - 2, cy - 5, 8, 10)

        cx_right = w - 12
        radius = 4 + 0.7 * (math.sin(self._pulse) + 1)
        p.setBrush(QColor(255, 230, 140, 240))
        p.setPen(Qt.NoPen)
        p.drawEllipse(int(cx_right - radius), int(cy - radius), int(2 * radius), int(2 * radius))

        ray_len = 6 + 1.2 * math.sin(self._pulse + 0.6)
        p.setPen(QColor(255, 235, 180, 200))
        for i in range(8):
            ang = i * (math.pi / 4.0)
            x1 = cx_right + math.cos(ang) * (radius + 1)
            y1 = cy + math.sin(ang) * (radius + 1)
            x2 = cx_right + math.cos(ang) * (radius + ray_len)
            y2 = cy + math.sin(ang) * (radius + ray_len)
            p.drawLine(int(x1), int(y1), int(x2), int(y2))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        w = self.width()
        h = self.height()
        margin = 22
        track_h = 6
        track_y = (h - track_h) // 2

        # base track
        base = QColor(255, 255, 255, 40)
        p.setPen(Qt.NoPen)
        p.setBrush(base)
        radius = track_h / 2
        p.drawRoundedRect(
            QRect(margin, track_y, w - margin * 2, track_h),
            radius,
            radius,
        )

        # thumb position
        t = self._value / 100.0
        track_w = w - margin * 2
        thumb_r = 10
        thumb_x = margin + int(t * track_w)
        thumb_x = max(margin + thumb_r, min(margin + track_w - thumb_r, thumb_x))

        # halo
        halo = 2 + 1.5 * (math.sin(self._pulse) + 1)
        halo_color = QColor(
            self.accent.red(),
            self.accent.green(),
            self.accent.blue(),
            90,
        )
        p.setBrush(halo_color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPoint(thumb_x, h // 2), int(thumb_r + halo), int(thumb_r + halo))

        # thumb core
        grad = QLinearGradient(thumb_x - thumb_r, 0, thumb_x + thumb_r, h)
        grad.setColorAt(0.0, QColor(255, 255, 255, 255))
        grad.setColorAt(1.0, QColor(240, 244, 255, 235))
        p.setBrush(grad)
        p.drawEllipse(QPoint(thumb_x, h // 2), thumb_r, thumb_r)

        # labels / brightness icons
        if self.label_left == "☾" and self.label_right == "☀":
            self._paint_brightness_icons(p, w, h)
        else:
            p.setPen(QColor(255, 255, 255, 210))
            if self.label_left:
                p.drawText(4, h // 2 + 4, self.label_left)
            if self.label_right:
                br = p.fontMetrics().boundingRect(self.label_right)
                p.drawText(w - br.width() - 4, h // 2 + 4, self.label_right)


# ---------- Quick Panel (Control Center) ----------

class QuickPanel(QWidget):
    """Horizontal Apple-style control center with fixed toggle behavior."""

    def __init__(self, accent: QColor, dark: bool, parent=None):
        super().__init__(parent)
        self.accent = accent
        self.dark = dark
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        self.bubble = HoverBubble(accent)

        self.frame = QFrame(self)
        self.frame.setObjectName("ccFrame")
        self.frame.setStyleSheet(
            f"""
            QFrame#ccFrame {{
                background-color: rgba(6,10,25,242);
                border-radius: 16px;
                border: 1px solid rgba(255,255,255,22);
            }}
            QLabel {{
                color: rgba(255,255,255,220);
                font-family: {BASE_FONT_FAMILY_CSS};
            }}
            QPushButton {{
                font-family: {BASE_FONT_FAMILY_CSS};
            }}
            """
        )

        root = QVBoxLayout(self.frame)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(10)

        # sliders row
        slider_row = QHBoxLayout()
        slider_row.setSpacing(18)

        # Display
        disp_col = QVBoxLayout()
        disp_lbl_row = QHBoxLayout()
        lbl_disp = QLabel("Display")
        lbl_disp.setStyleSheet("font-size:10px;font-weight:600;")
        self.display_pct = QLabel("70%")
        self.display_pct.setStyleSheet("font-size:9px;color:rgba(255,255,255,180);")
        disp_lbl_row.addWidget(lbl_disp)
        disp_lbl_row.addStretch(1)
        disp_lbl_row.addWidget(self.display_pct)
        disp_col.addLayout(disp_lbl_row)

        self.display_slider = SlimSlider(accent, initial=70, label_left="☾", label_right="☀")

        def on_disp(v):
            self.display_pct.setText(f"{v}%")
            self._set_brightness(v)

        self.display_slider.valueChanged = on_disp
        disp_col.addWidget(self.display_slider)

        # Sound
        snd_col = QVBoxLayout()
        snd_lbl_row = QHBoxLayout()
        lbl_snd = QLabel("Sound")
        lbl_snd.setStyleSheet("font-size:10px;font-weight:600;")
        self.sound_pct = QLabel("50%")
        self.sound_pct.setStyleSheet("font-size:9px;color:rgba(255,255,255,180);")
        snd_lbl_row.addWidget(lbl_snd)
        snd_lbl_row.addStretch(1)
        snd_lbl_row.addWidget(self.sound_pct)
        snd_col.addLayout(snd_lbl_row)

        self.sound_slider = SlimSlider(accent, initial=50, label_left="🔈", label_right="🔊")

        def on_snd(v):
            self.sound_pct.setText(f"{v}%")
            self._set_volume(v)

        self.sound_slider.valueChanged = on_snd
        snd_col.addWidget(self.sound_slider)

        slider_row.addLayout(disp_col, 1)
        slider_row.addLayout(snd_col, 1)
        root.addLayout(slider_row)

        # toggles row
        toggles_row = QHBoxLayout()
        toggles_row.setSpacing(10)

        def add_toggle(text, tooltip, handler=None):
            btn = QPushButton(text)
            btn.setFixedSize(24, 24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: rgba(255,255,255,6);
                    border-radius: 9px;
                    border: 1px solid rgba(255,255,255,30);
                    color: rgba(255,255,255,230);
                    font-size:10px;
                    font-weight:500;
                }}
                QPushButton:hover {{
                    background-color: qlineargradient(
                        x1:0,y1:0,x2:1,y2:1,
                        stop:0 rgba({self.accent.red()},{self.accent.green()},{self.accent.blue()},38),
                        stop:1 rgba(255,255,255,12)
                    );
                    border-color: rgba({self.accent.red()},{self.accent.green()},{self.accent.blue()},180);
                }}
                QPushButton:pressed {{
                    background-color: rgba(0,0,0,90);
                }}
                """
            )
            if tooltip:
                btn.setToolTip(tooltip)
            if handler:
                def wrapped():
                    handler()
                    self.hide_panel()
                btn.clicked.connect(wrapped)
            toggles_row.addWidget(btn)
            return btn

        add_toggle("Wi", "Wi-Fi settings",
                   lambda: open_settings_uri("ms-settings:network-wifi"))
        add_toggle("Bt", "Bluetooth",
                   lambda: open_settings_uri("ms-settings:bluetooth"))
        add_toggle("Up", "Windows Update",
                   lambda: open_settings_uri("ms-settings:windowsupdate"))
        add_toggle("Mic", "Microphone UI", self._mic_settings)
        add_toggle("SFC", "SFC /scannow", self._sfc)
        add_toggle("DISM", "DISM /RestoreHealth", self._dism)
        add_toggle("CHK", "CHKDSK /f /r", self._chkdsk)
        add_toggle("TM", "Task Manager", self._taskmgr)
        add_toggle("Reg", "Registry backup.reg", self._reg_backup)

        toggles_row.addStretch(1)
        root.addLayout(toggles_row)

        self.sys_label = QLabel("Control Center")
        self.sys_label.setStyleSheet(
            "font-size:8px;color:rgba(255,255,255,160);margin-top:2px;"
        )
        root.addWidget(self.sys_label)

        self._visible = False
        self.hide()

    def position_under_anchor(self, anchor_geo: QRect):
        if not anchor_geo.isValid():
            return
        w = 440
        h = self.frame.sizeHint().height() + 4
        x = anchor_geo.right() - w
        y = anchor_geo.bottom() + 8
        self.setGeometry(x, y, w, h)
        self.frame.setGeometry(0, 0, w, h)

    def show_panel(self):
        if self._visible:
            return
        self._visible = True
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()

        end_pos = self.pos()
        start_pos = end_pos - QPoint(0, 10)
        self.move(start_pos)

        fade = QPropertyAnimation(self, b"windowOpacity")
        fade.setDuration(180)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)

        slide = QPropertyAnimation(self, b"pos")
        slide.setDuration(180)
        slide.setStartValue(start_pos)
        slide.setEndValue(end_pos)
        slide.setEasingCurve(QEasingCurve.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)
        group.addAnimation(slide)
        group.start(QParallelAnimationGroup.DeleteWhenStopped)

    def hide_panel(self):
        if not self._visible or not self.isVisible():
            return
        self._visible = False

        start_pos = self.pos()
        end_pos = start_pos - QPoint(0, 10)

        fade = QPropertyAnimation(self, b"windowOpacity")
        fade.setDuration(130)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        fade.setEasingCurve(QEasingCurve.InCubic)

        slide = QPropertyAnimation(self, b"pos")
        slide.setDuration(130)
        slide.setStartValue(start_pos)
        slide.setEndValue(end_pos)
        slide.setEasingCurve(QEasingCurve.InCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)
        group.addAnimation(slide)

        def done():
            self.hide()

        group.finished.connect(done)
        group.start(QParallelAnimationGroup.DeleteWhenStopped)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        QTimer.singleShot(140, self._maybe_hide_on_leave)

    def _maybe_hide_on_leave(self):
        if (
            not self.rect().contains(self.mapFromGlobal(QCursor.pos()))
            and self._visible
        ):
            self.hide_panel()

    # behaviour hooks

    def _set_volume(self, value):
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
            sessions = AudioUtilities.GetAllSessions()
            for s in sessions:
                vol = s._ctl.QueryInterface(ISimpleAudioVolume)
                vol.SetMasterVolume(value / 100.0, None)
            self.sys_label.setText(f"Sound {value}%")
        except Exception:
            self.sys_label.setText("Volume control not available")

    def _set_brightness(self, value):
        try:
            import screen_brightness_control as sbc
            sbc.set_brightness(int(value))
            self.sys_label.setText(f"Display {value}%")
        except Exception:
            self.sys_label.setText("Brightness control not available")

    def _mic_settings(self):
        self.sys_label.setText("Opening microphone UI...")
        script = resource_path("newui.py")
        if not os.path.exists(script):
            self.sys_label.setText("newui.py not found")
            return
        try:
            python = "pythonw.exe" if getattr(sys, "frozen", False) else sys.executable
            subprocess.Popen([python, script])
        except Exception:
            self.sys_label.setText("Failed to open microphone UI")

    def _sfc(self):
        self.sys_label.setText("Running SFC...")
        run_admin_cmd("sfc /scannow", "SFC Scan")

    def _dism(self):
        self.sys_label.setText("Running DISM...")
        run_admin_cmd("DISM /Online /Cleanup-Image /RestoreHealth", "DISM")

    def _chkdsk(self):
        self.sys_label.setText("Running CHKDSK...")
        run_admin_cmd("chkdsk /f /r", "CHKDSK")

    def _taskmgr(self):
        self.sys_label.setText("Opening Task Manager...")
        subprocess.Popen("taskmgr", shell=True)

    def _reg_backup(self):
        self.sys_label.setText("Exporting registry...")
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        out = os.path.join(desktop, "backup.reg")
        try:
            subprocess.Popen(f'regedit.exe /e "{out}"', shell=True)
        except Exception:
            self.sys_label.setText("Registry backup failed")


# ---------- Top-right Capsule (status + animated weather + vector icons) ----------

class TopRightPanel(QWidget):
    """
    Unified capsule: [ WiFi | Mic | Battery/Bluetooth ] | [ animated sky-dot + time + date ]
    Gear click handled via external callback to open Control Center.
    """

    def __init__(self, accent: QColor, dark: bool, on_toggle_cc, parent=None):
        super().__init__(parent)
        self.accent = accent
        self.dark = dark
        self.on_toggle_cc = on_toggle_cc

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        shadow = QGraphicsDropShadowEffect(blurRadius=22, xOffset=0, yOffset=4)
        shadow.setColor(QColor(0, 0, 0, 210))
        self.setGraphicsEffect(shadow)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(10)

        # left icon row
        self.icon_row = QHBoxLayout()
        self.icon_row.setContentsMargins(0, 0, 0, 0)
        self.icon_row.setSpacing(8)

        def mk_pill(size=24):
            b = QPushButton("", self)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(size, size)
            b.setStyleSheet(
                f"""
                QPushButton{{
                    background-color: rgba(255,255,255,4);
                    border-radius:{size//2}px;
                    border:1px solid rgba(255,255,255,18);
                }}
                QPushButton:hover{{
                    background-color: qlineargradient(
                        x1:0,y1:0,x2:1,y2:1,
                        stop:0 rgba({self.accent.red()},{self.accent.green()},{self.accent.blue()},40),
                        stop:1 rgba(255,255,255,14)
                    );
                    border-color: rgba({self.accent.red()},{self.accent.green()},{self.accent.blue()},190);
                }}
                QPushButton:pressed{{
                    background-color: rgba(0,0,0,90);
                }}
                """
            )
            self.icon_row.addWidget(b)
            return b

        self.btn_wifi = mk_pill()
        self.btn_wifi.setToolTip("Wi-Fi settings")
        self.btn_wifi.clicked.connect(
            lambda: open_settings_uri("ms-settings:network-wifi")
        )

        self.btn_mic = mk_pill()
        self.btn_mic.setToolTip("Microphone UI (newui.py)")
        self.btn_mic.clicked.connect(self._open_mic)

        self.btn_power = mk_pill(size=34)  # battery pill
        self.btn_power.setToolTip("Battery / Bluetooth")

        self.btn_gear = mk_pill()
        self.btn_gear.setToolTip("Open Control Center")
        self.btn_gear.clicked.connect(self._toggle_cc)

        root.addLayout(self.icon_row)

        # right: animated weather + clock
        self.clock_layout = QHBoxLayout()
        self.clock_layout.setContentsMargins(8, 0, 0, 0)
        self.clock_layout.setSpacing(6)

        self.sky_label = QLabel()
        self.sky_label.setFixedSize(20, 20)
        self.clock_layout.addWidget(self.sky_label)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(0)

        self.time_label = QLabel()
        self.time_label.setStyleSheet(
            f"color: rgba(255,255,255,235); font-size:11px; font-weight:600; font-family:{BASE_FONT_FAMILY_CSS};"
        )
        self.time_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        self.date_label = QLabel()
        self.date_label.setStyleSheet(
            f"color: rgba(255,255,255,205); font-size:9px; font-family:{BASE_FONT_FAMILY_CSS};"
        )
        self.date_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

        text_col.addWidget(self.time_label)
        text_col.addWidget(self.date_label)
        self.clock_layout.addLayout(text_col)

        root.addLayout(self.clock_layout)

        # battery
        self.is_laptop = False
        self._psutil = None
        self._detect_battery()

        # animation state
        self._phase = 0.0
        self._sky_phase = 0.0

        self._update_time_and_sky()
        self._update_geometry()

        # timers
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)

        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._anim_tick)
        self.anim_timer.start(70)

        self.show()

    # geometry

    def _update_geometry(self):
        screen = QApplication.primaryScreen().availableGeometry()
        w = 280
        h = 54
        x = screen.right() - w - 20
        y = screen.top() + 8
        self.setGeometry(x, y, w, h)

    def gear_anchor_geo(self) -> QRect:
        r = self.btn_gear.geometry()
        tl = self.mapToGlobal(r.topLeft())
        return QRect(tl, r.size())

    # actions

    def _toggle_cc(self):
        if self.on_toggle_cc:
            self.on_toggle_cc(self.gear_anchor_geo())

    def _open_mic(self):
        script = resource_path("newui.py")
        if not os.path.exists(script):
            return
        try:
            python = "pythonw.exe" if getattr(sys, "frozen", False) else sys.executable
            subprocess.Popen([python, script])
        except Exception:
            pass

    def _detect_battery(self):
        try:
            import psutil
            self._psutil = psutil
            self.is_laptop = psutil.sensors_battery() is not None
        except Exception:
            self._psutil = None
            self.is_laptop = False

    # timers

    def _tick(self):
        self._update_time_and_sky()
        self.update()

    def _anim_tick(self):
        self._phase = (self._phase + 0.25) % (2 * math.pi)
        self._sky_phase = (self._sky_phase + 0.12) % (2 * math.pi)
        self._update_time_and_sky()
        self.update()

    # time / animated weather

    def _update_time_and_sky(self):
        now = datetime.now()
        self.time_label.setText(now.strftime("%H:%M"))
        self.date_label.setText(now.strftime("%d %b"))

        hour = now.hour
        pm = QPixmap(self.sky_label.size())
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)

        w = pm.width()
        h = pm.height()
        cx = w // 2
        cy = h // 2

        if 7 <= hour < 18:
            grad = QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0, QColor(110, 190, 255, 190))
            grad.setColorAt(1, QColor(40, 90, 170, 220))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(1, 1, w - 2, h - 2, 9, 9)

            sun_r = 4 + 1.2 * math.sin(self._sky_phase)
            p.setBrush(QColor(255, 230, 160, 255))
            p.drawEllipse(int(cx - sun_r), int(cy - sun_r), int(2 * sun_r), int(2 * sun_r))
        elif 18 <= hour < 21:
            grad = QLinearGradient(0, 0, w, h)
            grad.setColorAt(0, QColor(255, 180, 120, 210))
            grad.setColorAt(1, QColor(90, 70, 180, 230))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(1, 1, w - 2, h - 2, 9, 9)

            orb_r = 4
            offset = 2 * math.sin(self._sky_phase)
            p.setBrush(QColor(255, 220, 150, 255))
            p.drawEllipse(int(cx - orb_r + offset), int(cy - orb_r - offset),
                          int(2 * orb_r), int(2 * orb_r))
        else:
            p.setBrush(QColor(8, 10, 24, 230))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(1, 1, w - 2, h - 2, 9, 9)

            p.setBrush(QColor(230, 235, 255, 255))
            p.drawEllipse(cx - 4, cy - 4, 8, 8)
            p.setBrush(QColor(8, 10, 24, 255))
            p.drawEllipse(cx - 1, cy - 4, 7, 8)

            star_alpha = 160 + int(80 * (0.5 + 0.5 * math.sin(self._sky_phase * 2)))
            p.setBrush(QColor(240, 240, 255, star_alpha))
            p.drawEllipse(w - 6, 3, 2, 2)

        p.end()
        self.sky_label.setPixmap(pm)

    # painting: capsule + animated WiFi/Mic/Battery vector icons

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)
        radius = 18

        grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        if self.dark:
            base1 = QColor(4, 8, 18, 245)
            base2 = QColor(8, 10, 20, 245)
            tint = QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 38)
        else:
            base1 = QColor(245, 248, 252, 230)
            base2 = QColor(230, 236, 246, 230)
            tint = QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 24)
        grad.setColorAt(0.0, base1)
        grad.setColorAt(0.4, tint)
        grad.setColorAt(1.0, base2)

        p.setBrush(grad)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(rect, radius, radius)

        border = QColor(255, 255, 255, 22) if self.dark else QColor(0, 0, 0, 26)
        p.setBrush(Qt.NoBrush)
        p.setPen(border)
        p.drawRoundedRect(rect, radius, radius)

        # separator
        sep_x = self.icon_row.geometry().right() + 6
        p.setPen(QColor(255, 255, 255, 22))
        p.drawLine(sep_x, rect.top() + 8, sep_x, rect.bottom() - 8)

        # Wi-Fi
        wifi_r = self.btn_wifi.geometry()
        center = wifi_r.center()
        p.setBrush(Qt.NoBrush)
        for i in range(3):
            r = 4 + i * 3
            alpha = 140 + int(70 * (0.5 + 0.5 * math.sin(self._phase + i * 0.8)))
            p.setPen(QColor(255, 255, 255, alpha))
            arc_rect = QRect(center.x() - r, center.y() - r, r * 2, r * 2)
            p.drawArc(arc_rect, 40 * 16, 100 * 16)
        dot_alpha = 180 + int(60 * (0.5 + 0.5 * math.sin(self._phase * 1.5)))
        p.setBrush(QColor(255, 255, 255, dot_alpha))
        p.setPen(Qt.NoPen)
        p.drawEllipse(center.x() - 2, center.y() + 5, 4, 4)

        # Mic
        mic_r = self.btn_mic.geometry()
        cx, cy = mic_r.center().x(), mic_r.center().y()
        body_h = 8 + 1.0 * (0.5 + 0.5 * math.sin(self._phase * 1.4))
        p.setBrush(QColor(255, 255, 255, 230))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(cx - 3, int(cy - body_h / 2), 6, int(body_h), 3, 3)
        p.drawRect(cx - 1, cy + 3, 2, 4)
        p.setPen(QColor(255, 255, 255, 180))
        p.drawArc(QRect(cx - 6, cy - 1, 12, 8), 200 * 16, 140 * 16)

        # Battery / BT pill + centered %
        pow_r = self.btn_power.geometry()
        cx_p = pow_r.center().x()
        cy_p = pow_r.center().y()

        if self.is_laptop and self._psutil:
            try:
                batt = self._psutil.sensors_battery()
                pct = int(batt.percent) if batt else 0
            except Exception:
                pct = 0

            pill_rect = QRect(pow_r.x() + 2, pow_r.y() + 4, pow_r.width() - 4, pow_r.height() - 8)
            p.setBrush(QColor(8, 12, 22, 255))
            p.setPen(QColor(255, 255, 255, 40))
            p.drawRoundedRect(pill_rect, pill_rect.height() / 2, pill_rect.height() / 2)

            w_b = pill_rect.width() - 18
            h_b = 9
            bat = QRect(pill_rect.x() + 6, pill_rect.center().y() - h_b // 2, w_b, h_b)
            p.setPen(QColor(255, 255, 255, 230))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(bat, 2, 2)
            cap = QRect(bat.right() + 1, bat.top() + 2, 3, h_b - 4)
            p.drawRect(cap)

            fill_w = int((w_b - 4) * pct / 100)
            if fill_w > 0:
                grad_b = QLinearGradient(bat.left(), bat.top(), bat.right(), bat.bottom())
                grad_b.setColorAt(0.0, QColor(160, 255, 190, 255))
                grad_b.setColorAt(1.0, QColor(80, 220, 140, 255))
                p.setBrush(grad_b)
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(
                    QRect(bat.left() + 2, bat.top() + 2, fill_w, h_b - 4),
                    2,
                    2,
                )

            txt = f"{pct}%"
            font = p.font()
            font.setPointSize(8)
            font.setFamily("Segoe UI")
            p.setFont(font)
            metrics = p.fontMetrics()
            br = metrics.boundingRect(txt)
            text_x = pill_rect.x() + (pill_rect.width() - br.width()) // 2
            text_y = pill_rect.y() + (pill_rect.height() + br.height()) // 2 - 2
            p.setPen(QColor(220, 255, 230, 240))
            p.drawText(text_x, text_y, txt)
        else:
            pill_rect = QRect(pow_r.x() + 2, pow_r.y() + 4, pow_r.width() - 4, pow_r.height() - 8)
            p.setBrush(QColor(8, 12, 22, 255))
            p.setPen(QColor(255, 255, 255, 40))
            p.drawRoundedRect(pill_rect, pill_rect.height() / 2, pill_rect.height() / 2)

            p.setPen(QColor(255, 255, 255, 230))
            cx_bt = pill_rect.center().x()
            cy_bt = pill_rect.center().y()
            s = 6
            p.drawLine(cx_bt, cy_bt - s, cx_bt, cy_bt + s)
            p.drawLine(cx_bt, cy_bt - s, cx_bt + 4, cy_bt - 2)
            p.drawLine(cx_bt, cy_bt + s, cx_bt + 4, cy_bt + 2)
            p.drawLine(cx_bt, cy_bt, cx_bt + 4, cy_bt - 4)
            p.drawLine(cx_bt, cy_bt, cx_bt + 4, cy_bt + 4)

        # Gear
        gear_r = self.btn_gear.geometry()
        gcx, gcy = gear_r.center().x(), gear_r.center().y()
        p.setPen(QColor(255, 255, 255, 220))
        p.setBrush(Qt.NoBrush)
        radius_outer = 6
        for i in range(8):
            ang = math.radians(i * 45)
            x1 = gcx + math.cos(ang) * (radius_outer - 2)
            y1 = gcy + math.sin(ang) * (radius_outer - 2)
            x2 = gcx + math.cos(ang) * radius_outer
            y2 = gcy + math.sin(ang) * radius_outer
            p.drawLine(int(x1), int(y1), int(x2), int(y2))
        p.setBrush(QColor(255, 255, 255, 230))
        p.setPen(Qt.NoPen)
        p.drawEllipse(gcx - 2, gcy - 2, 4, 4)


# ---------- Icon Tile ----------

class IconTile(QPushButton):
    """
    A tile holds one or more app paths.
    len(paths) == 1 → normal icon
    len(paths) > 1 → merged icon box
    """

    def __init__(self, bar, paths, accent: QColor):
        super().__init__(bar)
        self.bar = bar
        self.paths = list(dict.fromkeys(p for p in paths if p))
        self.accent = accent

        self.setFixedSize(38, 38)
        self.setCursor(Qt.PointingHandCursor)
        self._drag_start = None
        self._dragging = False

        self.setStyleSheet(
            f"""
            QPushButton {{
                background-color: rgba(255,255,255,6);
                border-radius: 11px;
                border: 1px solid rgba(255,255,255,18);
            }}
            QPushButton:hover {{
                background-color: qradialgradient(
                    cx:0.5, cy:0.4, radius:1.0,
                    fx:0.5, fy:0.2,
                    stop:0 rgba({accent.red()},{accent.green()},{accent.blue()},55),
                    stop:1 rgba(255,255,255,18)
                );
                border: 1px solid rgba({accent.red()},{accent.green()},{accent.blue()},170);
            }}
            QPushButton:pressed {{
                background-color: rgba(0,0,0,90);
            }}
            """
        )
        self.refresh_icon()

    def label_text(self):
        names = [os.path.splitext(os.path.basename(p))[0] for p in self.paths]
        names = [n for n in names if n]
        if not names:
            return ""
        if len(names) == 1:
            return names[0]
        base = " + ".join(names[:2])
        if len(names) > 2:
            base += f" (+{len(names) - 2})"
        return base

    def _dominant_color(self) -> QColor:
        ic = self.icon()
        if ic.isNull():
            return self.accent
        pm = ic.pixmap(32, 32)
        if pm.isNull():
            return self.accent
        img = pm.toImage().convertToFormat(QImage.Format_ARGB32)
        r = g = b = count = 0
        for y in range(img.height()):
            for x in range(img.width()):
                c = QColor.fromRgba(img.pixel(x, y))
                if c.alpha() < 80:
                    continue
                r += c.red()
                g += c.green()
                b += c.blue()
                count += 1
        if count == 0:
            return self.accent
        return QColor(r // count, g // count, b // count)

    def refresh_icon(self):
        prov = QFileIconProvider()
        existing = [p for p in self.paths if os.path.exists(p)]

        if len(self.paths) >= 2:
            size = 30
            pm = QPixmap(size, size)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)

            bg = QColor(5, 10, 24, 245)
            border = QColor(255, 255, 255, 40)
            rect = QRect(0, 0, size - 1, size - 1)
            p.setBrush(bg)
            p.setPen(border)
            p.drawRoundedRect(rect, 10, 10)

            icon_size = 16
            drawn = 0
            for path in existing[:2]:
                ic = prov.icon(QFileInfo(path))
                if ic.isNull():
                    continue
                i = ic.pixmap(icon_size, icon_size)
                if drawn == 0:
                    p.drawPixmap(5, 5, icon_size, icon_size, i)
                elif drawn == 1:
                    p.drawPixmap(size - icon_size - 5,
                                 size - icon_size - 5,
                                 icon_size, icon_size, i)
                drawn += 1

            if drawn == 0:
                p.setPen(QColor(255, 255, 255, 110))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect.adjusted(6, 6, -6, -6), 6, 6)

            grad = QLinearGradient(4, 4, size - 4, size - 4)
            c = self.accent
            grad.setColorAt(0.0, QColor(c.red(), c.green(), c.blue(), 0))
            grad.setColorAt(0.5, QColor(c.red(), c.green(), c.blue(), 80))
            grad.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(rect.adjusted(3, 3, -3, -3), 9, 9)

            p.end()
            self.setIcon(QIcon(pm))
            self.setIconSize(QSize(size, size))
            return

        if self.paths:
            path = self.paths[0]
            if os.path.exists(path):
                icon = prov.icon(QFileInfo(path))
                if not icon.isNull():
                    self.setIcon(icon)
                    self.setIconSize(QSize(24, 24))
                    return

            pm = QPixmap(24, 24)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QColor(255, 255, 255, 140))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(2, 2, 20, 20, 5, 5)
            p.drawLine(6, 18, 18, 6)
            p.end()
            self.setIcon(QIcon(pm))
            self.setIconSize(QSize(24, 24))
        else:
            self.setText("?")

    def enterEvent(self, e):
        super().enterEvent(e)
        color = self._dominant_color()
        self.bar.show_icon_label(self, self.label_text(), color)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.bar.defer_hide_icon_label()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag_start = e.globalPosition().toPoint()
        elif e.button() == Qt.MiddleButton:
            for p in self.paths:
                launch_executable(p)
            e.accept()
            return
        elif e.button() == Qt.RightButton:
            self.show_context_menu(e.globalPosition().toPoint())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._drag_start:
            dist = (e.globalPosition().toPoint() - self._drag_start).manhattanLength()
            if dist > 8 and not self._dragging:
                self._dragging = True
                self.raise_()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._drag_start:
            dist = (e.globalPosition().toPoint() - self._drag_start).manhattanLength()
            global_pos = e.globalPosition().toPoint()
            if self._dragging:
                self.bar.handle_drop(self, global_pos)
            else:
                if dist <= 6 and e.button() == Qt.LeftButton:
                    self.bar.launch_tile(self)
            self._drag_start = None
            self._dragging = False
        super().mouseReleaseEvent(e)

    def show_context_menu(self, global_pos: QPoint):
        menu = QMenu()
        a_open = menu.addAction("Open")
        a_unpin = menu.addAction("Unpin")
        a_unmerge = None
        if len(self.paths) > 1:
            a_unmerge = menu.addAction("Unmerge")

        chosen = menu.exec(global_pos)
        if chosen == a_open:
            self.bar.launch_tile(self)
        elif chosen == a_unpin:
            self.bar.remove_tile(self)
        elif a_unmerge and chosen == a_unmerge:
            self.bar.unmerge_tile(self)


# ---------- Taskbar ----------

class Windows13Taskbar(QWidget):
    def __init__(self):
        super().__init__()
        self.accent, self.dark = get_accent_and_theme()

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)

        screen = QApplication.primaryScreen().availableGeometry()
        height = 54
        width = 220
        x = screen.center().x() - width // 2
        y = screen.top() + 8
        self.setGeometry(x, y, width, height)

        shadow = QGraphicsDropShadowEffect(blurRadius=26, xOffset=0, yOffset=6)
        shadow.setColor(QColor(0, 0, 0, 200))
        self.setGraphicsEffect(shadow)

        self.layout = QHBoxLayout(self)
        self.layout.setContentsMargins(10, 6, 10, 6)
        self.layout.setSpacing(8)

        self.icons_layout = QHBoxLayout()
        self.icons_layout.setContentsMargins(0, 0, 0, 0)
        self.icons_layout.setSpacing(6)

        self.icons_data = []
        self.first_run_done = False

        self.hover_bubble = HoverBubble(self.accent)
        self.label_owner = None
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self._hide_bubble_if_outside)

        self.active_tile = None
        self.autohide = True
        self.autohide_hidden = False
        self.cc_hover_enabled = False

        self._dragging_bar = False
        self._drag_offset = QPoint()
        self._intro_done = False

        self.load_config()

        # Start button
        self.start_button = self._create_start_button()
        self.layout.addWidget(self.start_button)

        # icons
        self.layout.addLayout(self.icons_layout)

        # add button
        self.add_button = self._create_add_button()
        self.layout.addWidget(self.add_button)

        # build tiles from config
        for d in self.icons_data:
            paths = d.get("paths") or []
            if paths:
                self._create_tile(paths)

        # Control Center
        self.quickpanel = QuickPanel(self.accent, self.dark, self)

        # Fusion animator
        self.fusion = FusionAnimator(self, self.accent)

        # Top-right capsule with CC toggle
        def _toggle_cc_from_panel(anchor_geo: QRect):
            if self.quickpanel._visible and self.quickpanel.isVisible():
                self.quickpanel.hide_panel()
            else:
                self.quickpanel.position_under_anchor(anchor_geo)
                self.quickpanel.show_panel()

        self.topright = TopRightPanel(self.accent, self.dark, _toggle_cc_from_panel)
        self.topright.installEventFilter(self)

        # initial CC pos
        self.quickpanel.position_under_anchor(self.topright.gear_anchor_geo())

        # autohide edge watcher
        self.edge_timer = QTimer(self)
        self.edge_timer.timeout.connect(self._check_edge_for_show)
        self.edge_timer.start(140)

        self._recalc_width()

        if not self.first_run_done:
            self.show_onboarding()
            self.first_run_done = True
            self.save_config()

    # visuals

    def _create_start_button(self):
        btn = QPushButton()
        btn.setFixedSize(30, 30)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(
            """
            QPushButton {
                background-color: transparent;
                border-radius: 8px;
                border: none;
            }
            QPushButton:hover {
                background-color: rgba(255,255,255,18);
            }
            QPushButton:pressed {
                background-color: rgba(0,0,0,90);
            }
            """
        )
        size = 18
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        c = self.accent
        s = 6
        g = 2
        col = QColor(c.red(), c.green(), c.blue(), 240)
        p.setBrush(col)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(0, 0, s, s, 2, 2)
        p.drawRoundedRect(s + g, 0, s, s, 2, 2)
        p.drawRoundedRect(0, s + g, s, s, 2, 2)
        p.drawRoundedRect(s + g, s + g, s, s, 2, 2)
        p.end()
        btn.setIcon(QIcon(pm))
        btn.setIconSize(QSize(size, size))
        btn.clicked.connect(trigger_start_menu)
        btn.setToolTip("Start")
        return btn

    def _create_add_button(self):
        b = QPushButton()
        b.setFixedSize(26, 26)
        b.setCursor(Qt.PointingHandCursor)

        size = 16
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        c = self.accent
        p.setPen(QColor(c.red(), c.green(), c.blue(), 220))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(1, 1, size - 2, size - 2)
        p.setPen(QColor(c.red(), c.green(), c.blue(), 255))
        p.drawLine(size // 2, 3, size // 2, size - 3)
        p.drawLine(3, size // 2, size - 3, size // 2)
        p.end()

        b.setIcon(QIcon(pm))
        b.setIconSize(QSize(size, size))
        b.setStyleSheet(
            """
            QPushButton {
                background-color: transparent;
                border-radius: 8px;
                border: none;
            }
            QPushButton:hover {
                background-color: rgba(255,255,255,18);
            }
            QPushButton:pressed {
                background-color: rgba(0,0,0,90);
            }
            """
        )
        b.setToolTip("Pin app (or drag & drop .exe/.lnk)")
        b.clicked.connect(self.add_icon_dialog)
        return b

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        radius = 16

        grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        if self.dark:
            base1 = QColor(6, 9, 18, 255)
            base2 = QColor(4, 6, 14, 255)
            tint = QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 40)
        else:
            base1 = QColor(245, 248, 252, 235)
            base2 = QColor(228, 234, 244, 225)
            tint = QColor(self.accent.red(), self.accent.green(), self.accent.blue(), 28)
        grad.setColorAt(0.0, base1)
        grad.setColorAt(0.5, tint)
        grad.setColorAt(1.0, base2)

        p.setBrush(grad)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(rect, radius, radius)

        border = QColor(255, 255, 255, 18) if self.dark else QColor(0, 0, 0, 26)
        p.setBrush(Qt.NoBrush)
        p.setPen(border)
        p.drawRoundedRect(rect, radius, radius)

        if self.active_tile:
            try:
                r = self.active_tile.geometry()
                underline = QRect(
                    r.x() + 8,
                    rect.bottom() - 4,
                    r.width() - 16,
                    2,
                )
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(
                    self.accent.red(),
                    self.accent.green(),
                    self.accent.blue(),
                    230,
                ))
                p.drawRoundedRect(underline, 2, 2)
            except RuntimeError:
                self.active_tile = None

    def showEvent(self, e):
        super().showEvent(e)
        if self._intro_done:
            return
        self._intro_done = True

        start_pos = self.pos() - QPoint(0, 14)
        end_pos = self.pos()
        self.move(start_pos)
        self.setWindowOpacity(0.0)

        anim_pos = QPropertyAnimation(self, b"pos")
        anim_pos.setDuration(260)
        anim_pos.setStartValue(start_pos)
        anim_pos.setEndValue(end_pos)
        anim_pos.setEasingCurve(QEasingCurve.OutCubic)

        anim_op = QPropertyAnimation(self, b"windowOpacity")
        anim_op.setDuration(260)
        anim_op.setStartValue(0.0)
        anim_op.setEndValue(1.0)
        anim_op.setEasingCurve(QEasingCurve.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(anim_pos)
        group.addAnimation(anim_op)
        group.start(QParallelAnimationGroup.DeleteWhenStopped)

    # onboarding

    def show_onboarding(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Windows 13 Taskbar – quick tour")
        dlg.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)
        layout = QVBoxLayout(dlg)
        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText(
            "• Native taskbar is hidden while this bar runs.\n"
            "• Start icon opens the real Start menu.\n"
            "• Drag & drop .exe/.lnk files onto the bar to pin.\n"
            "• Drag icons left/right to reorder.\n"
            "• Drag one icon onto another to merge.\n"
            "  - Merged tile shows combined icon box; click opens all.\n"
            "  - Right-click merged tile → Unmerge.\n"
            "• Hover icons for animated labels.\n"
            "• Top-right capsule: Wi-Fi, Mic, Battery/Bluetooth, Time/Date.\n"
            "• Gear icon toggles the Control Center.\n"
            "• Right-click bar background for options.\n"
        )
        layout.addWidget(text)
        btn = QPushButton("Got it")
        btn.clicked.connect(dlg.accept)
        layout.addWidget(btn)
        dlg.exec()

    # hover bubble

    def show_icon_label(self, tile: IconTile, text: str, color: QColor = None):
        if not text:
            return
        self.label_owner = tile
        center = tile.mapToGlobal(tile.rect().center())
        self.hover_bubble.show_bubble(center, text, color or self.accent)
        self.hide_timer.stop()

    def defer_hide_icon_label(self):
        self.hide_timer.start(80)

    def _hide_bubble_if_outside(self):
        if not self.label_owner:
            self.hover_bubble.hide_bubble()
            return
        pos = QCursor.pos()
        if self._global_in_widget(pos, self.label_owner):
            return
        for t in self.get_tiles():
            if self._global_in_widget(pos, t):
                return
        if self._global_in_widget(pos, self.hover_bubble):
            return
        self.label_owner = None
        self.hover_bubble.hide_bubble()

    # bar drag + menu (fixed conflict)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._dragging_bar = True
            self._drag_offset = e.globalPosition().toPoint() - self.pos()
        elif e.button() == Qt.RightButton:
            pos = e.position().toPoint()
            child = self.childAt(pos)
            if child in (None, self):
                self._show_bar_menu(e.globalPosition().toPoint())
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._dragging_bar:
            self.move(e.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        self._dragging_bar = False
        super().mouseReleaseEvent(e)

    def _show_bar_menu(self, global_pos: QPoint):
        menu = QMenu()
        a_autohide = menu.addAction("Auto-hide on launch")
        a_autohide.setCheckable(True)
        a_autohide.setChecked(self.autohide)

        a_hover = menu.addAction("Show Control Center on hover")
        a_hover.setCheckable(True)
        a_hover.setChecked(self.cc_hover_enabled)

        menu.addSeparator()
        a_open_cfg = menu.addAction("Open config folder")
        a_restart = menu.addAction("Restart taskbar")
        a_exit = menu.addAction("Exit")

        chosen = menu.exec(global_pos)
        if chosen == a_autohide:
            self.autohide = not self.autohide
            self.save_config()
        elif chosen == a_hover:
            self.cc_hover_enabled = not self.cc_hover_enabled
            self.save_config()
        elif chosen == a_open_cfg:
            folder = os.path.abspath(os.path.dirname(CONFIG_FILE))
            os.makedirs(folder, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        elif chosen == a_restart:
            python = sys.executable
            os.execl(python, python, *sys.argv)
        elif chosen == a_exit:
            QApplication.quit()

    # tiles

    def _create_tile(self, paths):
        tile = IconTile(self, paths, self.accent)
        self.icons_layout.addWidget(tile)
        self._recalc_width()

    def get_tiles(self):
        tiles = []
        for i in range(self.icons_layout.count()):
            w = self.icons_layout.itemAt(i).widget()
            if isinstance(w, IconTile):
                tiles.append(w)
        return tiles

    # pin / launch / remove

    def add_icon_dialog(self):
        exe, _ = QFileDialog.getOpenFileName(
            self,
            "Choose app (.exe / .lnk)",
            "",
            "Executables (*.exe *.lnk);;All Files (*)",
        )
        if exe:
            self._pin_paths([exe])

    def _pin_paths(self, paths):
        paths = [p for p in paths if p]
        if not paths:
            return
        self.icons_data.append({"paths": paths})
        self._create_tile(paths)
        self._sync_data_from_tiles()

    def launch_tile(self, tile: IconTile):
        for p in tile.paths:
            launch_executable(p)
        self.active_tile = tile
        self.update()
        self.quickpanel.hide_panel()
        self._maybe_autohide_after_launch()

    def remove_tile(self, tile: IconTile):
        self.icons_layout.removeWidget(tile)
        tile.deleteLater()
        if tile is self.active_tile:
            self.active_tile = None
        self._sync_data_from_tiles()
        self._recalc_width()

    def unmerge_tile(self, tile: IconTile):
        if len(tile.paths) <= 1:
            return
        index = self.icons_layout.indexOf(tile)
        paths = tile.paths[:]
        tile.paths = [paths[0]]
        tile.refresh_icon()
        for offset, p in enumerate(paths[1:], start=1):
            nt = IconTile(self, [p], self.accent)
            self.icons_layout.insertWidget(index + offset, nt)
        self._sync_data_from_tiles()
        self._recalc_width()

    # drag / merge / reorder

    def handle_drop(self, source: IconTile, global_pos: QPoint):
        tiles = self.get_tiles()
        if source not in tiles:
            return

        for t in tiles:
            if t is source:
                continue
            r = QRect(t.mapToGlobal(QPoint(0, 0)), t.size())
            if r.contains(global_pos):
                self._merge_tiles(source, t)
                return

        tiles.remove(source)
        drop_x = global_pos.x()
        insert = 0
        best = 10 ** 9
        for i, t in enumerate(tiles):
            cx = t.mapToGlobal(t.rect().center()).x()
            d = abs(drop_x - cx)
            if d < best:
                best = d
                insert = i + (drop_x > cx)
        self.icons_layout.removeWidget(source)
        self.icons_layout.insertWidget(insert, source)
        self._sync_data_from_tiles()
        self._recalc_width()

    def _merge_tiles(self, src: IconTile, dst: IconTile):
        def finalize():
            merged_paths = dst.paths[:]
            for p in src.paths:
                if p not in merged_paths:
                    merged_paths.append(p)
            self.icons_layout.removeWidget(src)
            src.deleteLater()
            dst.paths = merged_paths
            dst.refresh_icon()
            self._sync_data_from_tiles()
            self._recalc_width()
        self.fusion.play_widgets(src, dst, finalize)

    # Control Center hover using top-right panel

    def eventFilter(self, obj, event):
        if obj is self.topright and self.cc_hover_enabled:
            if event.type() == QEvent.Enter:
                self.quickpanel.position_under_anchor(self.topright.gear_anchor_geo())
                self.quickpanel.show_panel()
            elif event.type() == QEvent.Leave:
                QTimer.singleShot(80, self._maybe_hide_panel)
        return super().eventFilter(obj, event)

    def _maybe_hide_panel(self):
        pos = QCursor.pos()
        if (
            not self._global_in_widget(pos, self)
            and not self._global_in_widget(pos, self.quickpanel)
            and not self._global_in_widget(pos, self.topright)
        ):
            self.quickpanel.hide_panel()

    # drag & drop pinning

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            for url in e.mimeData().urls():
                p = url.toLocalFile()
                if p.lower().endswith((".exe", ".lnk")):
                    e.acceptProposedAction()
                    return
        e.ignore()

    def dropEvent(self, e):
        if not e.mimeData().hasUrls():
            return
        for url in e.mimeData().urls():
            p = url.toLocalFile()
            if p.lower().endswith((".exe", ".lnk")):
                self._pin_paths([p])
        e.acceptProposedAction()

    # autohide

    def _maybe_autohide_after_launch(self):
        if not self.autohide or self.autohide_hidden:
            return
        self.autohide_hidden = True

        start_pos = self.pos()
        end_pos = start_pos - QPoint(0, 24)

        anim_pos = QPropertyAnimation(self, b"pos")
        anim_pos.setDuration(160)
        anim_pos.setStartValue(start_pos)
        anim_pos.setEndValue(end_pos)
        anim_pos.setEasingCurve(QEasingCurve.InCubic)

        anim_op = QPropertyAnimation(self, b"windowOpacity")
        anim_op.setDuration(160)
        anim_op.setStartValue(1.0)
        anim_op.setEndValue(0.05)
        anim_op.setEasingCurve(QEasingCurve.InCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(anim_pos)
        group.addAnimation(anim_op)
        group.start(QParallelAnimationGroup.DeleteWhenStopped)

    def _check_edge_for_show(self):
        if not self.autohide or not self.autohide_hidden:
            return
        screen = QApplication.primaryScreen().availableGeometry()
        pos = QCursor.pos()
        if abs(pos.y() - screen.top()) <= 2:
            self.autohide_hidden = False
            end_pos = QPoint(
                screen.center().x() - self.width() // 2,
                screen.top() + 8,
            )
            start_pos = end_pos - QPoint(0, 24)
            self.move(start_pos)
            self.setWindowOpacity(0.05)

            anim_pos = QPropertyAnimation(self, b"pos")
            anim_pos.setDuration(160)
            anim_pos.setStartValue(start_pos)
            anim_pos.setEndValue(end_pos)
            anim_pos.setEasingCurve(QEasingCurve.OutCubic)

            anim_op = QPropertyAnimation(self, b"windowOpacity")
            anim_op.setDuration(160)
            anim_op.setStartValue(0.05)
            anim_op.setEndValue(1.0)
            anim_op.setEasingCurve(QEasingCurve.OutCubic)

            group = QParallelAnimationGroup(self)
            group.addAnimation(anim_pos)
            group.addAnimation(anim_op)
            group.start(QParallelAnimationGroup.DeleteWhenStopped)

    # util / config

    def _recalc_width(self):
        """Auto-resize bar based on tile count while staying centered."""
        screen = QApplication.primaryScreen().availableGeometry()
        tiles = len(self.get_tiles())
        base = 10 + 30 + 8 + 26 + 10  # margins + start + gap + add + padding
        width = base + tiles * (38 + 6)
        width = max(200, min(width, screen.width() - 40))
        x = screen.center().x() - width // 2
        y = screen.top() + 8
        self.setGeometry(x, y, width, self.height())

    @staticmethod
    def _global_in_widget(global_pos: QPoint, w: QWidget):
        if not w or not w.isVisible():
            return False
        rect = QRect(w.mapToGlobal(QPoint(0, 0)), w.size())
        return rect.contains(global_pos)

    def _sync_data_from_tiles(self):
        self.icons_data = [{"paths": t.paths} for t in self.get_tiles()]
        self.save_config()

    def load_config(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    d = json.load(f)
                self.icons_data = d.get("icons", [])
                self.first_run_done = d.get("first_run_done", False)
                self.autohide = d.get("autohide", True)
                self.cc_hover_enabled = d.get("cc_hover_enabled", False)
            except Exception:
                self.icons_data = []
                self.first_run_done = False
                self.autohide = True
                self.cc_hover_enabled = False
        else:
            self.icons_data = []
            self.first_run_done = False
            self.autohide = True
            self.cc_hover_enabled = False

    def save_config(self):
        data = {
            "icons": self.icons_data,
            "first_run_done": self.first_run_done,
            "autohide": self.autohide,
            "cc_hover_enabled": self.cc_hover_enabled,
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass


# ---------- main ----------

if __name__ == "__main__":
    app = QApplication(sys.argv)

    # Global font: Segoe UI / SF-style
    base_font = QFont("Segoe UI", 9)
    app.setFont(base_font)

    configure_shortcut_arrow()
    hide_all_taskbars()

    bar = Windows13Taskbar()
    bar.show()

    def _on_quit():
        try:
            restore_shortcut_arrow()
        finally:
            show_all_taskbars()

    app.aboutToQuit.connect(_on_quit)

    sys.exit(app.exec())
