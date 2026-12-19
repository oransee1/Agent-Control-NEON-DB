import ctypes
import sys
import traceback
from datetime import datetime
from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import main as backend


class QueryWorker(QThread):
    """백그라운드 스레드에서 LLM 질의 및 요약 데이터 생성을 수행합니다."""

    log_received = pyqtSignal(str)
    result_ready = pyqtSignal(str, object, object, str)
    error_occurred = pyqtSignal(str)

    def __init__(self, query: str, parent=None):
        super().__init__(parent)
        self.query = query

    def run(self):
        try:
            self.log_received.emit(f"[질문] {self.query}")
            answer = backend.send_message(self.query, on_log=self.log_received.emit)
            summary_df, top_df, title_text = backend.prepare_review_summary(self.query, answer=answer)
            self.result_ready.emit(answer, summary_df, top_df, title_text)
        except Exception:
            self.error_occurred.emit(traceback.format_exc())


class ReviewAnalyzerWindow(QMainWindow):
    """입력창, 출력창, 시각화 결과창(Seaborn + Pandas 표), 로그창을 제공하는 메인 윈도우입니다."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("쇼핑몰 리뷰 분석 에이전트 (PyQt6)")
        icon_path = _get_icon_path()
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1480, 940)
        self.kr_fp = backend._setup_kr_font_for_viz()
        self.log_file_path = backend.WORK / "logs" / "review_agent.log"
        self.log_file_path.parent.mkdir(parents=True, exist_ok=True)
        self.worker = None

        self._init_ui()
        self._apply_styles()

    def _make_panel(self, title: str):
        frame = QFrame()
        frame.setObjectName("panelFrame")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        title_label = QLabel(title)
        title_label.setObjectName("panelTitle")
        layout.addWidget(title_label)
        return frame, layout

    def _init_ui(self):
        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.setSpacing(12)

        # 1. 입력창
        input_panel, input_panel_layout = self._make_panel("1. 입력창")
        input_layout = QHBoxLayout()
        input_layout.setSpacing(10)

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("질문을 입력하세요 (예: 폴로 맨투맨과 뉴발란스 740 리뷰 비교해줘)")
        self.input_edit.setMinimumHeight(44)
        self.input_edit.returnPressed.connect(self._on_submit)

        self.send_btn = QPushButton("질문 전송")
        self.send_btn.setMinimumSize(130, 44)
        self.send_btn.clicked.connect(self._on_submit)

        self.reset_btn = QPushButton("대화 초기화")
        self.reset_btn.setMinimumSize(130, 44)
        self.reset_btn.clicked.connect(self._on_reset)

        input_layout.addWidget(self.input_edit, stretch=1)
        input_layout.addWidget(self.send_btn)
        input_layout.addWidget(self.reset_btn)
        input_panel_layout.addLayout(input_layout)
        root_layout.addWidget(input_panel)

        # 메인 수직 스플리터: 상단(출력창 + 시각화 결과창) / 하단(로그창)
        main_splitter = QSplitter(Qt.Orientation.Vertical)
        main_splitter.setHandleWidth(4)

        # 상단 수평 스플리터: 좌측(출력창) / 우측(시각화 결과창)
        top_splitter = QSplitter(Qt.Orientation.Horizontal)
        top_splitter.setHandleWidth(4)

        # 2. 출력창
        output_panel, output_layout = self._make_panel("2. 출력창")

        self.output_text = QTextEdit()
        self.output_text.setReadOnly(True)
        self.output_text.setPlaceholderText("질문을 전송하면 AI 분석 결과가 여기에 표시됩니다.")
        output_layout.addWidget(self.output_text)
        top_splitter.addWidget(output_panel)

        # 3. 시각화 결과창 (Seaborn 그래프 + Pandas 표)
        viz_panel, viz_layout = self._make_panel("3. 시각화 결과창 (Seaborn 그래프 + Pandas 표)")

        viz_splitter = QSplitter(Qt.Orientation.Vertical)
        viz_splitter.setHandleWidth(4)

        self.figure = Figure(figsize=(8, 4.5), dpi=110)
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setMinimumHeight(280)
        viz_splitter.addWidget(self.canvas)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["상품명", "리뷰수", "평균별점"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.table.setVerticalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        viz_splitter.addWidget(self.table)
        viz_splitter.setSizes([420, 240])

        viz_layout.addWidget(viz_splitter)
        top_splitter.addWidget(viz_panel)
        top_splitter.setSizes([560, 880])

        main_splitter.addWidget(top_splitter)

        # 4. 로그창
        log_panel, log_layout = self._make_panel("4. 로그창")

        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setPlaceholderText("도구 호출 및 실행 로그가 실시간으로 표시됩니다.")
        log_layout.addWidget(self.log_text)
        main_splitter.addWidget(log_panel)

        main_splitter.setSizes([660, 200])
        root_layout.addWidget(main_splitter, stretch=1)

    def _apply_styles(self):
        self.setStyleSheet(
            """
            QWidget {
                font-family: "Malgun Gothic", "NanumGothic", sans-serif;
                font-size: 13pt;
                color: #1e293b;
            }
            QWidget#centralWidget {
                background-color: #f1f5f9;
            }
            QSplitter {
                background-color: #f1f5f9;
            }
            QSplitter::handle {
                background-color: #cbd5e1;
                border-radius: 1px;
            }
            QSplitter::handle:horizontal {
                width: 2px;
                margin: 2px 1px;
            }
            QSplitter::handle:vertical {
                height: 2px;
                margin: 1px 2px;
            }
            QSplitter::handle:hover {
                background-color: #94a3b8;
            }
            QFrame#panelFrame {
                border: 1px solid #cbd5e1;
                border-radius: 8px;
                background-color: #ffffff;
            }
            QLabel#panelTitle {
                font-size: 14pt;
                font-weight: bold;
                color: #0f172a;
                padding-bottom: 4px;
                border-bottom: 1px solid #e2e8f0;
            }
            QLineEdit {
                font-size: 13.5pt;
                padding: 6px 12px;
                border: 1.5px solid #94a3b8;
                border-radius: 6px;
                background-color: #f8fafc;
            }
            QLineEdit:focus {
                border-color: #2563eb;
                background-color: #ffffff;
            }
            QPushButton {
                font-size: 13pt;
                font-weight: bold;
                border-radius: 6px;
                padding: 6px 14px;
                background-color: #2563eb;
                color: #ffffff;
                border: none;
            }
            QPushButton:hover {
                background-color: #1d4ed8;
            }
            QPushButton:disabled {
                background-color: #94a3b8;
            }
            QTextEdit {
                font-size: 13pt;
                border: 1px solid #e2e8f0;
                border-radius: 6px;
                padding: 8px;
                background-color: #f8fafc;
            }
            QTableWidget {
                font-size: 12.5pt;
                border: 1px solid #e2e8f0;
                border-radius: 6px;
                gridline-color: #e2e8f0;
                background-color: #ffffff;
                alternate-background-color: #f8fafc;
            }
            QHeaderView::section {
                font-size: 13pt;
                font-weight: bold;
                background-color: #e2e8f0;
                color: #0f172a;
                padding: 6px 10px;
                border: none;
            }
            QScrollBar:horizontal {
                height: 14px;
                background: #f1f5f9;
                border-radius: 7px;
            }
            QScrollBar::handle:horizontal {
                background: #94a3b8;
                min-width: 30px;
                border-radius: 7px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #64748b;
            }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
                width: 0px;
            }
            """
        )
        self.reset_btn.setStyleSheet(
            "QPushButton { background-color: #64748b; color: #ffffff; font-size: 13pt; font-weight: bold; border-radius: 6px; }"
            "QPushButton:hover { background-color: #475569; }"
            "QPushButton:disabled { background-color: #94a3b8; }"
        )
        self.log_text.setFont(QFont("Malgun Gothic", 12))

    def _set_busy(self, busy: bool):
        self.input_edit.setEnabled(not busy)
        self.send_btn.setEnabled(not busy)
        self.reset_btn.setEnabled(not busy)
        self.send_btn.setText("분석 중..." if busy else "질문 전송")

    def _write_log_file(self, text: str):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(self.log_file_path, "a", encoding="utf-8") as f:
            for line in text.splitlines() or [""]:
                f.write(f"[{timestamp}] {line}\n")

    def _append_log(self, text: str):
        self.log_text.append(text)
        scrollbar = self.log_text.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())
        self._write_log_file(text)

    def _on_submit(self):
        query = self.input_edit.text().strip()
        if not query or (self.worker is not None and self.worker.isRunning()):
            return

        self._set_busy(True)
        self.log_text.clear()
        self.output_text.setPlainText("데이터를 조회하고 분석 중입니다...")
        self.table.setRowCount(0)
        self.figure.clear()
        self.figure.patch.set_facecolor("white")
        ax = self.figure.add_subplot(111)
        ax.text(
            0.5,
            0.5,
            "데이터를 조회하고 분석 중입니다...",
            ha="center",
            va="center",
            fontsize=14,
            color="#475569",
            fontproperties=self.kr_fp,
        )
        ax.axis("off")
        self.canvas.draw()

        self.worker = QueryWorker(query, self)
        self.worker.log_received.connect(self._append_log)
        self.worker.result_ready.connect(self._on_result_ready)
        self.worker.error_occurred.connect(self._on_error)
        self.worker.finished.connect(lambda: self._set_busy(False))
        self.worker.start()

    def _on_result_ready(self, answer: str, summary_df, top_df, title_text: str):
        self.output_text.setPlainText(answer)
        backend.draw_summary_figure(self.figure, top_df, title_text, self.kr_fp)
        self.canvas.draw()
        self._populate_table(summary_df)
        row_cnt = len(summary_df) if summary_df is not None else 0
        self._append_log(f"[시각화 완료] {title_text or '데이터 없음'} (표 {row_cnt}행)")

    def _populate_table(self, summary_df):
        self.table.setRowCount(0)
        if summary_df is None or summary_df.empty:
            return

        cols = list(summary_df.columns)
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)

        self.table.setRowCount(len(summary_df))
        for row_idx, (_, row) in enumerate(summary_df.iterrows()):
            is_total_row = str(row.iloc[0]).startswith("총계")
            for col_idx, col_name in enumerate(cols):
                val = row[col_name]
                if col_name in ("리뷰수", "언급횟수"):
                    text = f"{int(val):,}"
                elif col_name == "비율(%)":
                    text = f"{float(val):.1f}%"
                elif col_name == "평균별점":
                    text = f"{float(val):.2f}"
                else:
                    text = str(val)

                item = QTableWidgetItem(text)
                if col_idx > 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if is_total_row:
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.table.setItem(row_idx, col_idx, item)

        self.table.resizeColumnsToContents()
        for col_idx in range(len(cols)):
            self.table.setColumnWidth(col_idx, self.table.columnWidth(col_idx) + 24)

    def _on_error(self, err_trace: str):
        self.output_text.setPlainText("오류가 발생했습니다. 아래 로그창을 확인해주세요.")
        self._append_log(f"[오류]\n{err_trace}")

    def _on_reset(self):
        backend.messages.clear()
        backend.last_product_rows = None
        backend.last_review_rows = None
        self.input_edit.clear()
        self.output_text.clear()
        self.log_text.clear()
        self.table.setRowCount(0)
        self.figure.clear()
        self.canvas.draw()
        self._append_log("[시스템] 대화 내역과 화면을 초기화했습니다.")


def _get_icon_path() -> Path:
    icon_path = backend.WORK / "icon.png"
    if not icon_path.exists() and hasattr(sys, "_MEIPASS"):
        bundled = Path(sys._MEIPASS) / "icon.png"
        if bundled.exists():
            return bundled
    return icon_path


def run_gui():
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ReviewAnalyzer.App")
    app = QApplication.instance() or QApplication(sys.argv)
    icon_path = _get_icon_path()
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = ReviewAnalyzerWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    run_gui()
