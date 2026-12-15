"""Search and read bundled answers without an internet connection."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from app import guide


class Reference(QDialog):
    def __init__(self, parent, query="", mode=""):
        super().__init__(parent)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(990, 650)
        self.setWindowTitle("PyNote · 크롤링 질문과 답변")
        layout = QVBoxLayout(self)
        self.mode = QComboBox()
        self.mode.addItem("전체", "")
        self.mode.addItem("Selenium", "selenium")
        self.mode.addItem("API", "api")
        self.mode.setCurrentIndex(max(0, self.mode.findData(mode)))
        self.query = QLineEdit(query)
        self.query.setPlaceholderText("예: StaleElementReferenceException은 왜 발생해?")
        self.query.setClearButtonEnabled(True)
        bar = QHBoxLayout()
        bar.addWidget(self.mode)
        bar.addWidget(self.query, 1)
        layout.addLayout(bar)
        self.count = QLabel()
        self.count.setObjectName("hint")
        layout.addWidget(self.count)
        panes = QSplitter()
        layout.addWidget(panes, 1)
        self.items = QListWidget()
        self.items.setWordWrap(True)
        self.items.setSpacing(5)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        panes.addWidget(self.items)
        detail = QWidget()
        content = QVBoxLayout(detail)
        self.title = QLabel()
        self.title.setObjectName("title")
        self.answer = QLabel()
        for widget in (self.title, self.answer):
            widget.setTextFormat(Qt.PlainText)
            widget.setTextInteractionFlags(Qt.TextSelectableByMouse)
            widget.setWordWrap(True)
            content.addWidget(widget)
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        content.addWidget(self.code, 1)
        self.copy = QPushButton("예시 코드 복사")
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(self.code.toPlainText()))
        self.edit = QPushButton("편집기에서 분석 · 수정")
        self.edit.clicked.connect(self.open_example)
        actions = QHBoxLayout()
        actions.addWidget(self.copy)
        actions.addWidget(self.edit)
        content.addLayout(actions)
        panes.addWidget(detail)
        panes.setSizes([340, 620])
        self.items.currentRowChanged.connect(self.show_answer)
        self.query.textChanged.connect(self.lookup)
        self.mode.currentIndexChanged.connect(self.lookup)
        self.lookup()
        self.query.setFocus()
        self.query.selectAll()

    def open_example(self):
        from app.editor import PythonEditor
        editor = PythonEditor(self.code.toPlainText())
        editor.setParent(self.window().parentWidget(), Qt.Window)
        editor.setAttribute(Qt.WA_DeleteOnClose)
        editor.setWindowTitle("PyNote · 예시 코드 조각 편집")
        editor.resize(1000, 700)
        editor.show()

    def lookup(self):
        query = self.query.text().strip()
        mode = self.mode.currentData()
        self.items.clear()
        self.results = (guide.search(query, mode, limit=20) if query else
                        [item for item in guide.TOPICS if not mode or item["mode"] == mode])
        self.count.setText(f"내장 지식 {len(guide.TOPICS)}건  ·  {len(self.results)}건 표시  ·  오프라인 검색")
        self.items.addItems([f"{item['mode'].upper()}  ·  {item['title']}" for item in self.results])
        if self.results:
            self.items.setCurrentRow(0)
        else:
            self.show_answer(-1)

    def show_answer(self, row):
        self.copy.setEnabled(row >= 0)
        self.edit.setEnabled(row >= 0)
        if row < 0:
            self.title.setText("관련 답변을 찾지 못했습니다.")
            self.answer.setText("오류 이름이나 함수명을 입력하거나 검색어를 지워 전체 목록을 확인하세요.")
            self.code.clear()
            return
        item = self.results[row]
        self.title.setText(item["title"])
        self.answer.setText(item["answer"])
        self.code.setPlainText(item["code"])
