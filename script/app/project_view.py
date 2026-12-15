import re
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QThread, Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from app.project import Catalogue
from app.editor import PythonEditor
from app.assistant import LocalAssistant


class Scanner(QThread):
    progress = Signal(int)

    def __init__(self, catalogue, folder, parent):
        super().__init__(parent)
        self.catalogue = catalogue
        self.folder = folder
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = self.catalogue.scan(self.folder, self.progress.emit, self.isInterruptionRequested)
        except Exception as error:
            self.error = str(error)


class ProjectView(QDialog):
    def __init__(self, parent, db=None):
        super().__init__(parent)
        self.resize(1080, 720)
        self.setWindowTitle("PyNote · 내 코드 학습")
        self.catalogue = Catalogue(db or Path(QStandardPaths.writableLocation(
            QStandardPaths.AppLocalDataLocation), "PyNote", "catalogue.db"))
        self.worker = None
        self.assistant = LocalAssistant(self.catalogue)
        self.hits = []
        layout = QVBoxLayout(self)
        title = QLabel("내 코드 학습   /   프로젝트 폴더")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addWidget(QLabel("하위 Python 파일을 실행하지 않고 분석합니다. PC에 경로·함수명·호출 위치·검토 정보만 색인합니다."))
        bar = QHBoxLayout()
        layout.addLayout(bar)
        root = self.catalogue.root()
        self.path = QLineEdit(str(root or ""))
        self.path.setPlaceholderText(r"예: D:\projects\crawlers   ·   경로 입력 후 Enter")
        self.path.returnPressed.connect(self.scan)
        self.pick = QPushButton("폴더 선택")
        self.pick.clicked.connect(self.choose)
        self.go = QPushButton("분석 · 갱신")
        self.go.setObjectName("action")
        self.go.clicked.connect(self.scan)
        self.clear = QPushButton("색인 삭제")
        self.clear.clicked.connect(self.forget)
        for item in (self.path, self.pick, self.go, self.clear):
            bar.addWidget(item)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setObjectName("tag")
        layout.addWidget(self.status)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.mode = QComboBox()
        self.mode.addItems(["전체", "Selenium", "API", "Python", "오류"])
        self.mode.currentIndexChanged.connect(self.lookup)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setPlaceholderText("예: click_element 어디서 호출해?  ·  CSV 저장  ·  코드 검토  ·  함수 목록")
        self.query.returnPressed.connect(self.ask)
        search = QPushButton("내 코드에 질문")
        search.clicked.connect(self.ask)
        bar.addWidget(self.mode)
        bar.addWidget(self.query, 1)
        bar.addWidget(search)
        self.chat = QPlainTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setMaximumHeight(155)
        self.chat.setStyleSheet("background:#e8f6f3; color:#164c46; font-size:14px;")
        self.chat.hide()
        layout.addWidget(self.chat)
        split = QSplitter()
        layout.addWidget(split, 1)
        self.items = QListWidget()
        self.items.currentRowChanged.connect(self.select)
        split.addWidget(self.items)
        details = QWidget()
        side = QVBoxLayout(details)
        self.answer = QLabel()
        self.answer.setTextFormat(Qt.PlainText)
        self.answer.setWordWrap(True)
        self.answer.setTextInteractionFlags(Qt.TextSelectableByMouse)
        side.addWidget(self.answer)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        side.addWidget(self.preview, 1)
        self.edit = QPushButton("전체 파일 분석 · 수정안 보기")
        self.edit.clicked.connect(self.open_editor)
        side.addWidget(self.edit)
        split.addWidget(details)
        split.setSizes([380, 650])
        self.status.setText(f"저장된 색인 · {root}" if root else "폴더 하나를 선택하면 분석을 시작합니다.")
        self.lookup()

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "분석할 프로젝트 폴더", self.path.text())
        if folder:
            self.path.setText(folder)
            self.scan()

    def scan(self):
        if self.worker:
            self.worker.requestInterruption()
            self.status.setText("분석 취소 중…")
            return
        folder = self.path.text().strip().strip('"')
        if not folder:
            self.status.setText("폴더 경로를 입력하세요.")
            return
        self.worker = Scanner(self.catalogue, folder, self)
        self.worker.progress.connect(lambda n: self.status.setText(f"{n}개 파일 확인 중…"))
        self.worker.finished.connect(self.done)
        self.status.setText("폴더를 분석합니다…")
        self.go.setText("분석 취소")
        for item in (self.pick, self.path, self.clear):
            item.setEnabled(False)
        self.worker.start()

    def done(self):
        task, self.worker = self.worker, None
        task.deleteLater()
        self.go.setText("분석 · 갱신")
        for item in (self.pick, self.path, self.clear):
            item.setEnabled(True)
        if task.error:
            self.status.setText(f"{task.error} · 현재 색인: {self.catalogue.root() or '없음'}")
            return
        count, reused, errors = task.result
        self.status.setText(f"분석 완료 · .py {count}개 확인 · 변경 없음 {reused}개 · 오류·제외 {errors}건")
        self.path.setText(str(self.catalogue.root()))
        self.assistant = LocalAssistant(self.catalogue)
        self.chat.clear()
        self.chat.hide()
        self.lookup()

    def forget(self):
        if QMessageBox.question(self, "색인 삭제", "이 PC의 분석 색인만 삭제합니다. 원본은 유지됩니다. 계속할까요?") == QMessageBox.Yes:
            self.catalogue.forget()
            self.assistant = LocalAssistant(self.catalogue)
            self.chat.clear()
            self.chat.hide()
            self.path.clear()
            self.status.setText("로컬 색인을 삭제했습니다.")
            self.lookup()

    def ask(self):
        question = self.query.text().strip()
        if not question:
            self.lookup()
            return
        try:
            name = self.assistant.resolve(question)
            answer = self.assistant.answer(question)
        except ValueError as error:
            self.chat.appendPlainText(f"PyNote  ·  {error}\n")
            self.chat.show()
            return
        self.chat.appendPlainText(f"나  ·  {question}\nPyNote  ·  {answer}\n")
        self.chat.show()
        if name and "::" in name:
            self.lookup(name.rsplit("::", 1)[0])
            self.query.selectAll()
            return
        if name and re.search("어디서|호출|사용처", question):
            self.lookup(name + " 호출")
        elif name and re.search("그 함수|인자|매개|정의", question):
            self.lookup(name + " 정의")
        else:
            self.lookup()
        self.query.selectAll()

    def lookup(self, override=None):
        mode = self.mode.currentText() if self.mode.currentIndex() else ""
        self.hits = self.catalogue.search(override if isinstance(override, str) else self.query.text(), mode)
        self.items.clear()
        for hit in self.hits:
            self.items.addItem(f"{hit.kind} · {hit.name[:55]}\n{hit.path}:{hit.line}")
            self.items.item(self.items.count()-1).setToolTip(hit.explain())
        if self.hits:
            self.items.setCurrentRow(0)
        else:
            self.select(-1)

    def select(self, index):
        self.preview.clear()
        self.edit.setEnabled(False)
        if index < 0:
            self.answer.setText("표시할 결과가 없습니다. 폴더를 분석하거나 다른 검색어를 입력하세요.")
            return
        hit = self.hits[index]
        self.answer.setText(f"상위 {len(self.hits)}건 중 {index+1} · {hit.mode}\n{self.catalogue.describe(hit)}")
        if not hit.digest:
            return
        try:
            lines = self.catalogue.source(hit).splitlines()
        except (OSError, ValueError, SyntaxError, LookupError) as error:
            self.answer.setText(f"원본 확인 필요: {error}")
            return
        start = max(0, hit.line-4)
        stop = min(len(lines), max(hit.end+3, hit.line+15), start+200)
        self.preview.setPlainText("\n".join(f"{n+1:4}  {lines[n]}" for n in range(start, stop)))
        self.edit.setEnabled(True)

    def open_editor(self):
        hit = self.hits[self.items.currentRow()]
        try:
            source = self.catalogue.source(hit)
        except (OSError, ValueError, SyntaxError, LookupError) as error:
            self.answer.setText(str(error))
            return
        editor = PythonEditor(source, self.catalogue)
        if hit.kind in ("함수", "호출"):
            editor.source.assistant.focus = hit.name.split(".")[-1]
        editor.setParent(self.parentWidget(), Qt.Window)
        editor.setAttribute(Qt.WA_DeleteOnClose)
        editor.setWindowTitle("PyNote · " + hit.path)
        editor.filename.setText(hit.path)
        editor.resize(1000, 700)
        block = editor.source.document().findBlockByNumber(hit.line-1)
        if block.isValid():
            editor.source.setTextCursor(QTextCursor(block))
        editor.show()
        editor.source.centerCursor()
