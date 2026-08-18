from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import (
    QProcess,
    QTimer,
)
from PySide6.QtNetwork import (
    QHostAddress,
    QTcpServer,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from agent_config import AgentConfig
from region_config import (
    CaptureRegion,
    load_region,
    save_region,
)
from ui.capture_frame import CaptureFrame
from ui.live_preview import LivePreview


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle(
            "Quotex Vision AI — 1900×850 Live Reader"
        )
        self.resize(
            1100,
            820,
        )

        self.config = AgentConfig()

        self.running = False
        self.worker = None
        self.worker_socket = None
        self.server = QTcpServer(self)

        self.server.newConnection.connect(
            self._accept_worker
        )

        self.rx_buffer = b""

        self.frame = CaptureFrame(
            self.region.width,
            self.region.height,
        )
        self.preview = LivePreview()

        self.region = (
            load_region(
                CaptureRegion(
                    left=0,
                    top=0,
                    width=1900,
                    height=850,
                )
            )
        )

        self.frame.move(
            self.region.left,
            self.region.top,
        )

        self.last_message = time.monotonic()
        self.restart_count = 0
        self.last_frame = 0
        self.restart_times = []
        self.last_capture_backend = "—"

        self._build_ui()

        self.poller = QTimer(
            self
        )
        self.poller.timeout.connect(
            self._sync_region
        )
        self.poller.start(250)

        self.watchdog = QTimer(
            self
        )
        self.watchdog.timeout.connect(
            self._watchdog
        )
        self.watchdog.start(1000)

    # ============================================================
    # UI
    # ============================================================
    def _build_ui(self):
        central = QWidget()
        layout = QVBoxLayout(
            central
        )

        title = QLabel(
            "QUOTEX VISION AI — "
            "1900×850 LIVE SCREEN READER"
        )
        title.setStyleSheet(
            "font-size:22px;font-weight:800;"
        )

        layout.addWidget(
            title
        )

        subtitle = QLabel(
            "Place the transparent 1900×850 frame "
            "over the Quotex chart, lock it, then start live reading."
        )
        layout.addWidget(
            subtitle
        )

        controls = QHBoxLayout()

        self.show_frame_btn = QPushButton(
            "SHOW 1900×850 FRAME"
        )
        self.show_frame_btn.clicked.connect(
            self.show_frame
        )
        controls.addWidget(
            self.show_frame_btn
        )

        self.lock_btn = QPushButton(
            "LOCK FRAME"
        )
        self.lock_btn.clicked.connect(
            self.toggle_lock
        )
        controls.addWidget(
            self.lock_btn
        )

        self.start_btn = QPushButton(
            "START LIVE READING"
        )
        self.start_btn.clicked.connect(
            self.start_live
        )
        controls.addWidget(
            self.start_btn
        )

        self.stop_btn = QPushButton(
            "STOP"
        )
        self.stop_btn.clicked.connect(
            self.stop_live
        )
        controls.addWidget(
            self.stop_btn
        )

        layout.addLayout(
            controls
        )

        preview_box = QGroupBox(
            "LIVE QUOTEX FEED — 1900×850 CAPTURE"
        )
        preview_layout = QVBoxLayout(
            preview_box
        )

        preview_controls = QHBoxLayout()

        self.preview_start_btn = QPushButton(
            "START PREVIEW"
        )
        self.preview_start_btn.clicked.connect(
            self.start_preview
        )
        preview_controls.addWidget(
            self.preview_start_btn
        )

        self.preview_stop_btn = QPushButton(
            "STOP PREVIEW"
        )
        self.preview_stop_btn.clicked.connect(
            self.stop_preview
        )
        preview_controls.addWidget(
            self.preview_stop_btn
        )

        self.preview_status = QLabel(
            "PREVIEW STOPPED"
        )
        preview_controls.addWidget(
            self.preview_status
        )

        preview_layout.addLayout(
            preview_controls
        )

        preview_layout.addWidget(
            self.preview
        )

        layout.addWidget(
            preview_box
        )

        position = QGroupBox(
            "CAPTURE REGION — FIXED SIZE"
        )
        grid = QGridLayout(
            position
        )

        grid.addWidget(
            QLabel("X:"),
            0,
            0,
        )

        self.x_spin = QSpinBox()
        self.x_spin.setRange(
            -10000,
            10000,
        )
        self.x_spin.setValue(
            self.region.left
        )
        self.x_spin.valueChanged.connect(
            self._position_changed
        )
        grid.addWidget(
            self.x_spin,
            0,
            1,
        )

        grid.addWidget(
            QLabel("Y:"),
            0,
            2,
        )

        self.y_spin = QSpinBox()
        self.y_spin.setRange(
            -10000,
            10000,
        )
        self.y_spin.setValue(
            self.region.top
        )
        self.y_spin.valueChanged.connect(
            self._position_changed
        )
        grid.addWidget(
            self.y_spin,
            0,
            3,
        )

        grid.addWidget(
            QLabel("Width:"),
            0,
            4,
        )

        self.width_spin = QSpinBox()
        self.width_spin.setRange(
            320,
            10000,
        )
        self.width_spin.setValue(
            self.region.width
        )
        grid.addWidget(
            self.width_spin,
            0,
            5,
        )

        grid.addWidget(
            QLabel("Height:"),
            1,
            4,
        )

        self.height_spin = QSpinBox()
        self.height_spin.setRange(
            180,
            10000,
        )
        self.height_spin.setValue(
            self.region.height
        )
        grid.addWidget(
            self.height_spin,
            1,
            5,
        )

        self.apply_size_btn = QPushButton(
            "APPLY SIZE"
        )
        self.apply_size_btn.clicked.connect(
            self.apply_capture_size
        )
        grid.addWidget(
            self.apply_size_btn,
            2,
            4,
            1,
            2,
        )

        self.region_status = QLabel(
            "Region: —"
        )
        grid.addWidget(
            self.region_status,
            1,
            0,
            1,
            6,
        )

        position.setLayout(
            grid
        )
        layout.addWidget(
            position
        )

        status = QGroupBox(
            "LIVE READER STATUS"
        )
        status_grid = QGridLayout(
            status
        )

        self.status_labels = {}

        for row, name in enumerate([
            "Worker",
            "Capture",
            "Capture Backend",
            "Patterns",
            "Chart",
            "Capture Errors",
            "Chart Confidence",
            "Candles",
            "Current Candle",
            "Current Direction",
            "Prediction",
            "UP",
            "DOWN",
            "Confidence",
            "Agreement",
            "FPS",
            "Latency",
            "Frame",
            "Restarts",
        ]):
            status_grid.addWidget(
                QLabel(name),
                row // 4,
                (row % 4) * 2,
            )

            value = QLabel(
                "—"
            )

            status_grid.addWidget(
                value,
                row // 4,
                (row % 4) * 2 + 1,
            )

            self.status_labels[name] = value

        layout.addWidget(
            status
        )

        table_box = QGroupBox(
            "LIVE CANDLES — TRACKED"
        )
        table_layout = QVBoxLayout(
            table_box
        )

        self.table = QTableWidget(
            0,
            9,
        )

        self.table.setHorizontalHeaderLabels([
            "TRACK",
            "STATE",
            "DIR",
            "VISION",
            "AGE",
            "OPEN(px)",
            "CLOSE(px)",
            "WICK",
            "CURRENT",
        ])

        table_layout.addWidget(
            self.table
        )

        layout.addWidget(
            table_box
        )

        self.setCentralWidget(
            central
        )

    def start_preview(self):
        self._save_current_region(
            self.x_spin.value(),
            self.y_spin.value(),
        )

        self.preview.set_region(
            self.region
        )

        self.preview.start()

        self.preview_status.setText(
            "LIVE PREVIEW RUNNING"
        )

    def stop_preview(self):
        self.preview.stop()

        self.preview_status.setText(
            "PREVIEW STOPPED"
        )

    def apply_capture_size(self):
        width = max(
            320,
            int(
                self.width_spin.value()
            ),
        )
        height = max(
            180,
            int(
                self.height_spin.value()
            ),
        )

        self.frame.set_region_size(
            width,
            height,
        )

        self.region = CaptureRegion(
            left=self.frame.x(),
            top=self.frame.y(),
            width=width,
            height=height,
        )

        save_region(
            self.region
        )

        self.preview.set_region(
            self.region
        )

        self.width_spin.blockSignals(
            True
        )
        self.width_spin.setValue(
            self.frame.width()
        )
        self.width_spin.blockSignals(
            False
        )

        self.height_spin.blockSignals(
            True
        )
        self.height_spin.setValue(
            self.frame.height()
        )
        self.height_spin.blockSignals(
            False
        )

        self.region_status.setText(
            (
                f"Region: "
                f"({self.region.left}, {self.region.top}) → "
                f"({self.region.right}, {self.region.bottom}) "
                f"| SIZE {width}×{height}"
            )
        )

    # ============================================================
    # Region frame
    # ============================================================
    def show_frame(self):
        self.frame.move(
            self.x_spin.value(),
            self.y_spin.value(),
        )

        self.frame.show()
        self.frame.raise_()

        self._save_current_region()

    def toggle_lock(self):
        locked = not self.frame.locked

        self.frame.set_locked(
            locked
        )

        self.lock_btn.setText(
            "UNLOCK FRAME"
            if locked
            else "LOCK FRAME"
        )

        self._save_current_region()

    def _position_changed(self):
        if self.frame.locked:
            return

        self.frame.move(
            self.x_spin.value(),
            self.y_spin.value(),
        )

        self._save_current_region()

    def _sync_region(self):
        if not self.frame.isVisible():
            return

        pos = self.frame.frameGeometry().topLeft()

        if (
            pos.x()
            != self.x_spin.value()
        ):
            self.x_spin.blockSignals(
                True
            )
            self.x_spin.setValue(
                pos.x()
            )
            self.x_spin.blockSignals(
                False
            )

        if (
            pos.y()
            != self.y_spin.value()
        ):
            self.y_spin.blockSignals(
                True
            )
            self.y_spin.setValue(
                pos.y()
            )
            self.y_spin.blockSignals(
                False
            )

        self.region_status.setText(
            (
                f"Region: "
                f"({pos.x()}, {pos.y()}) → "
                f"({pos.x()+1900}, {pos.y()+850}) "
                f"| SIZE {self.region.width}×{self.region.height}"
            )
        )

        self._save_current_region(
            pos.x(),
            pos.y(),
        )

        self.preview.set_region(
            self.region
        )

    def _save_current_region(
        self,
        left=None,
        top=None,
    ):
        if left is None:
            left = (
                self.frame.x()
                if self.frame.isVisible()
                else self.x_spin.value()
            )

        if top is None:
            top = (
                self.frame.y()
                if self.frame.isVisible()
                else self.y_spin.value()
            )

        width = (
            int(self.width_spin.value())
            if hasattr(self, "width_spin")
            else int(self.region.width)
        )

        height = (
            int(self.height_spin.value())
            if hasattr(self, "height_spin")
            else int(self.region.height)
        )

        self.region = CaptureRegion(
            left=int(left),
            top=int(top),
            width=width,
            height=height,
        )

        save_region(
            self.region
        )

        if hasattr(
            self,
            "preview",
        ):
            self.preview.set_region(
                self.region
            )

    # ============================================================
    # Worker
    # ============================================================
    def start_live(self):
        self.apply_capture_size()
        self.start_preview()
        self.show_frame()

        if not self.frame.locked:
            self.frame.set_locked(
                True
            )
            self.lock_btn.setText(
                "UNLOCK FRAME"
            )

        self._save_current_region()

        if self.running:
            return

        if not self.server.isListening():
            if not self.server.listen(
                QHostAddress.LocalHost
            ):
                self.status_labels[
                    "Worker"
                ].setText(
                    "IPC ERROR"
                )
                return

        self.running = True
        self.restart_count = 0
        self._start_worker()

    def _worker_program(self):
        if getattr(
            sys,
            "frozen",
            False,
        ):
            exe = (
                Path(sys.executable)
                .resolve()
                .parent
                / "QuotexVisionAI-Guardian.exe"
            )
            return (
                str(exe),
                [
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(
                        self.server.serverPort()
                    ),
                ],
            )

        return (
            sys.executable,
            [
                str(
                    Path(__file__)
                    .resolve()
                    .parent.parent
                    / "supervisor_entry.py"
                ),
                "--host",
                "127.0.0.1",
                "--port",
                str(
                    self.server.serverPort()
                ),
            ],
        )

    def _start_worker(self):
        if not self.running:
            return

        program, args = (
            self._worker_program()
        )

        if self.worker is not None:
            try:
                if (
                    self.worker.state()
                    != QProcess.NotRunning
                ):
                    return
            except Exception:
                pass

        self.worker = QProcess(
            self
        )

        self.worker.setProcessChannelMode(
            QProcess.SeparateChannels
        )

        self.worker.readyReadStandardError.connect(
            self._read_worker_error
        )

        self.worker.errorOccurred.connect(
            self._worker_error
        )

        self.worker.finished.connect(
            self._worker_finished
        )

        self.worker.start(
            program,
            args,
        )

        self.status_labels[
            "Worker"
        ].setText(
            "GUARDIAN STARTING"
        )

    def _accept_worker(self):
        while self.server.hasPendingConnections():
            self.worker_socket = (
                self.server.nextPendingConnection()
            )

            self.rx_buffer = b""

            self.worker_socket.readyRead.connect(
                self._read_socket
            )

            self.worker_socket.disconnected.connect(
                self._worker_disconnected
            )

            self.status_labels[
                "Worker"
            ].setText(
                "GUARDIAN CONNECTED"
            )

    def _read_socket(self):
        if self.worker_socket is None:
            return

        self.rx_buffer += bytes(
            self.worker_socket.readAll()
        )

        while b"\n" in self.rx_buffer:
            raw, self.rx_buffer = (
                self.rx_buffer.split(
                    b"\n",
                    1,
                )
            )

            if not raw.strip():
                continue

            try:
                message = json.loads(
                    raw.decode(
                        "utf-8",
                        errors="replace",
                    )
                )
            except Exception:
                continue

            self.last_message = (
                time.monotonic()
            )

            self._handle_message(
                message
            )

    def _read_worker_error(self):
        if self.worker is None:
            return

        raw = bytes(
            self.worker.readAllStandardError()
        )

        if raw:
            self.status_labels[
                "Worker"
            ].setText(
                "ERROR — SEE LOG"
            )

    def _worker_error(
        self,
        error,
    ):
        self.status_labels[
            "Worker"
        ].setText(
            "PROCESS ERROR"
        )

    def _record_worker_failure(
        self,
        reason,
    ):
        now = time.monotonic()

        self.restart_times = [
            t
            for t in self.restart_times
            if now - t < 60.0
        ]

        self.restart_times.append(
            now
        )

        self.restart_count += 1

        self.status_labels[
            "Worker"
        ].setText(
            f"FAILED • {reason}"
        )

        # Never enter an infinite restart storm.
        if len(
            self.restart_times
        ) >= 3:
            self.running = False

            self.status_labels[
                "Worker"
            ].setText(
                "STOPPED • 3 FAILURES / 60s"
            )

            return False

        delay = min(
            8.0,
            1.0
            * (
                2 ** (
                    len(
                        self.restart_times
                    ) - 1
                )
            ),
        )

        QTimer.singleShot(
            int(delay * 1000),
            self._start_worker,
        )

        return True

    def _worker_finished(
        self,
        exit_code,
        exit_status,
    ):
        if not self.running:
            return

        self._record_worker_failure(
            f"EXIT {exit_code}"
        )

    def _worker_disconnected(self):
        if not self.running:
            return

        # The GUI is connected to the guardian. The actual analysis worker
        # may restart independently underneath it. Do not kill the guardian
        # or enter a restart storm just because the child disconnected.
        self.status_labels[
            "Worker"
        ].setText(
            "GUARDED • RECONNECTING"
        )

    def stop_live(self):
        self.preview.stop()
        self.running = False

        if self.worker is not None:
            try:
                self.worker.kill()
            except Exception:
                pass

            self.worker = None

        if self.worker_socket is not None:
            try:
                self.worker_socket.disconnectFromHost()
            except Exception:
                pass

            self.worker_socket = None

        self.status_labels[
            "Worker"
        ].setText(
            "STOPPED"
        )

    # ============================================================
    # Message parsing
    # ============================================================
    def _handle_message(
        self,
        message,
    ):
        kind = message.get(
            "type"
        )

        if kind == "worker_ready":
            self.status_labels[
                "Worker"
            ].setText(
                "GUARDIAN LIVE"
            )
            return

        if kind == "heartbeat":
            self.status_labels[
                "Worker"
            ].setText(
                "LIVE"
            )
            return

        if kind == "status":
            self.status_labels[
                "Capture"
            ].setText(
                "SCANNING"
            )

            chart = (
                message.get(
                    "chart",
                    {},
                )
                or {}
            )

            self._update_chart(
                chart
            )

            return

        if kind == "capture_error":
            backend = (
                message.get(
                    "backend",
                    {},
                )
                or {}
            )

            self.last_capture_backend = (
                str(
                    backend.get(
                        "backend",
                        "FAILED",
                    )
                )
            )

            self.status_labels[
                "Worker"
            ].setText(
                "LIVE • CAPTURE RETRY"
            )

            self.status_labels[
                "Capture Errors"
            ].setText(
                str(
                    backend.get(
                        "failures",
                        0,
                    )
                )
            )

            self.status_labels[
                "Capture Backend"
            ].setText(
                self.last_capture_backend
            )

            return

        if kind == "frame":
            self._update_frame(
                message
            )

    def _update_chart(
        self,
        chart,
    ):
        locked = chart.get(
            "locked",
            False,
        )

        self.status_labels[
            "Chart"
        ].setText(
            "LOCKED"
            if locked
            else "SCANNING"
        )

        self.status_labels[
            "Chart Confidence"
        ].setText(
            f"{float(chart.get('confidence',0))*100:.1f}%"
        )

        self.status_labels[
            "Capture"
        ].setText(
            "1900×850"
        )

    def _update_frame(
        self,
        message,
    ):
        self.last_frame = int(
            message.get(
                "frame_id",
                0,
            )
        )

        candles = message.get(
            "candles",
            [],
        )

        current_id = int(
            message.get(
                "current_track_id",
                -1,
            )
        )

        current = next(
            (
                c for c in candles
                if int(
                    c.get(
                        "track_id",
                        -1,
                    )
                )
                == current_id
            ),
            None,
        )

        agent = (
            message.get(
                "agent",
                {},
            )
            or {}
        )

        chart = (
            message.get(
                "chart",
                {},
            )
            or {}
        )

        health = (
            message.get(
                "health",
                {},
            )
            or {}
        )

        backend = (
            health.get(
                "capture_backend",
                {},
            )
            or {}
        )

        self.last_capture_backend = str(
            backend.get(
                "backend",
                "—",
            )
        )

        self.status_labels[
            "Capture Backend"
        ].setText(
            self.last_capture_backend
        )

        self._update_chart(
            chart
        )

        self.status_labels[
            "Candles"
        ].setText(
            str(
                len(candles)
            )
        )

        self.status_labels[
            "Current Candle"
        ].setText(
            (
                f"T{current_id:03d}"
                if current_id >= 0
                else "—"
            )
        )

        self.status_labels[
            "Current Direction"
        ].setText(
            (
                "BULLISH"
                if (
                    current is not None
                    and current.get(
                        "bullish",
                        False,
                    )
                )
                else (
                    "BEARISH"
                    if current is not None
                    else "—"
                )
            )
        )

        self.status_labels[
            "Prediction"
        ].setText(
            str(
                agent.get(
                    "prediction",
                    "WAITING",
                )
            )
        )
        signal_data = (
            message.get(
                "signal",
                {},
            )
            or {}
        )
        diagnostics = (
            signal_data.get(
                "diagnostics",
                {},
            )
            or {}
        )
        patterns = diagnostics.get(
            "patterns",
            [],
        )

        self.status_labels[
            "Patterns"
        ].setText(
            ", ".join(
                p.get(
                    "name",
                    "",
                )
                for p in patterns
            )
            or "NONE"
        )

        self.status_labels[
            "UP"
        ].setText(
            f"{float(agent.get('up_probability',0.5))*100:.1f}%"
        )

        self.status_labels[
            "DOWN"
        ].setText(
            f"{float(agent.get('down_probability',0.5))*100:.1f}%"
        )

        self.status_labels[
            "Confidence"
        ].setText(
            f"{float(agent.get('confidence',0))*100:.1f}%"
        )

        self.status_labels[
            "Agreement"
        ].setText(
            f"{float(agent.get('agreement',0))*100:.1f}%"
        )

        self.status_labels[
            "FPS"
        ].setText(
            str(
                health.get(
                    "effective_fps",
                    "—",
                )
            )
        )

        self.status_labels[
            "Latency"
        ].setText(
            f"{health.get('total_ms','—')} ms"
        )

        self.status_labels[
            "Frame"
        ].setText(
            str(
                self.last_frame
            )
        )

        self.status_labels[
            "Restarts"
        ].setText(
            str(
                self.restart_count
            )
        )

        self._update_table(
            candles
        )

        self.frame.set_tracking(
            candles,
            agent,
            chart,
            self.last_frame,
        )

        self.preview.set_analysis(
            candles,
            agent,
        )

        self.preview_status.setText(
            (
                "LIVE PREVIEW • "
                f"{self.preview.fps:.1f} FPS • "
                f"Worker: "
                f"{self.status_labels['Worker'].text()}"
            )
        )

    def _update_table(
        self,
        candles,
    ):
        self.table.setRowCount(
            len(candles)
        )

        for row, candle in enumerate(
            candles
        ):
            direction = (
                "BULL"
                if candle.get(
                    "bullish",
                    False,
                )
                else "BEAR"
            )

            wick = (
                f"{float(candle.get('upper_wick_px',0)):.0f}/"
                f"{float(candle.get('lower_wick_px',0)):.0f}"
            )

            values = [
                f"T{int(candle.get('track_id',-1)):03d}",
                str(
                    candle.get(
                        "track_state",
                        "",
                    )
                ),
                direction,
                f"{float(candle.get('confidence',0))*100:.1f}%",
                str(
                    candle.get(
                        "track_age",
                        0,
                    )
                ),
                f"{float(candle.get('open_px',0)):.1f}",
                f"{float(candle.get('close_px',0)):.1f}",
                wick,
                (
                    "YES"
                    if candle.get(
                        "is_current",
                        False,
                    )
                    else ""
                ),
            ]

            for col, value in enumerate(
                values
            ):
                self.table.setItem(
                    row,
                    col,
                    QTableWidgetItem(
                        value
                    ),
                )

    def _watchdog(self):
        if not self.running:
            return

        if (
            time.monotonic()
            - self.last_message
            > 8.0
        ):
            self.status_labels[
                "Worker"
            ].setText(
                "HEARTBEAT LOST"
            )

    def closeEvent(
        self,
        event,
    ):
        self.stop_live()

        try:
            self.server.close()
        except Exception:
            pass

        self.frame.hide()

        event.accept()
