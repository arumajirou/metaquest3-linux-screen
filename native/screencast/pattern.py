import os
import json
import signal
import sys

from PyQt6.QtCore import Qt, QTimer, QRect
from PyQt6.QtGui import QColor, QPainter, QFont
from PyQt6.QtWidgets import QApplication, QWidget

target = sys.argv[1]

damage_mode = os.environ.get(
    "VRP_DAMAGE_MODE", "full"
)

interval_ms = int(
    os.environ.get("VRP_INTERVAL_MS", "33")
)

assert damage_mode in {"full", "small"}
assert interval_ms in {16, 33, 100, 200}


app = QApplication([sys.argv[0]])
app.setQuitOnLastWindowClosed(True)

screens = [
    screen for screen in app.screens()
    if screen.name() == target
]

if len(screens) != 1:
    print(
        json.dumps({
            "error": "TARGET_SCREEN_NOT_UNIQUE",
            "target": target,
            "screens": [
                s.name() for s in app.screens()
            ],
        }),
        flush=True,
    )
    sys.exit(2)

screen = screens[0]

if not target.startswith("Virtual-vrp-"):
    sys.exit(3)


class Pattern(QWidget):
    def __init__(self):
        super().__init__()

        self.frame = 0

        self.setWindowTitle("VR Platform Test Pattern")

        self.setWindowFlag(
            Qt.WindowType.FramelessWindowHint,
            True,
        )

        self.setAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating,
            True,
        )

        self.resize(640, 360)

        self.timer = QTimer(self)

        self.timer.setTimerType(
            Qt.TimerType.PreciseTimer
        )

        self.timer.timeout.connect(self.advance)

    def advance(self):
        self.frame += 1

        if damage_mode == "small":
            self.update(QRect(0, 0, 320, 180))
        else:
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)

        if damage_mode == "small":
            painter.fillRect(self.rect(), QColor("#202020"))

            painter.fillRect(
                QRect(0, 0, 320, 180),
                QColor.fromHsv(
                    self.frame * 7 % 360,
                    210,
                    190,
                ),
            )

            painter.fillRect(
                QRect(
                    self.frame * 11 % 280,
                    0,
                    40,
                    180,
                ),
                QColor("#ffffff"),
            )

            painter.end()
            return


        w = self.width()
        h = self.height()

        color = QColor.fromHsv(
            self.frame * 7 % 360,
            210,
            190,
        )

        painter.fillRect(
            self.rect(),
            color,
        )

        x = (self.frame * 19) % max(1, w)

        painter.fillRect(
            QRect(x, 0, 80, h),
            QColor("#ffffff"),
        )

        painter.setPen(QColor("#ffffff"))

        painter.setFont(
            QFont("Sans Serif", 24)
        )

        painter.drawText(
            self.rect(),
            Qt.AlignmentFlag.AlignCenter,
            f"VR TEST\nFRAME {self.frame}",
        )

        painter.end()


window = Pattern()

window.winId()

handle = window.windowHandle()

if handle is None:
    sys.exit(4)

handle.setScreen(screen)
window.setGeometry(screen.geometry())
window.showFullScreen()


def ready():
    actual = handle.screen()

    if actual is None or actual.name() != target:
        print("PATTERN_WRONG_SCREEN", flush=True)
        app.exit(5)
        return

    print(
        json.dumps({
            "status": "PATTERN_READY",
            "screen": actual.name(),
            "width": window.width(),
            "height": window.height(),
            "timer_interval_ms": interval_ms,
            "damage_mode": damage_mode,
        }),
        flush=True,
    )

    window.timer.start(interval_ms)


signal.signal(
    signal.SIGTERM,
    lambda *_: app.quit(),
)

QTimer.singleShot(1000, ready)

# Safety deadline.
QTimer.singleShot(90000, app.quit)

sys.exit(app.exec())
