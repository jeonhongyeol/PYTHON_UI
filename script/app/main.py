import re
import sys
from pathlib import Path

import pandas as pd
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QSyntaxHighlighter
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QComboBox, QFileDialog, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QTabWidget, QTableWidget,
    QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from app.designer import Designer, save_pair
from app.editor import PythonEditor
from app.api_data import ApiData
from app.reference import Reference
from app.project_view import ProjectView
from app import recipes, workflows as wf
from app.search import GROUPS, TOPICS, search

STYLE = """
QWidget {background:#f6f8fc; color:#192942; font-size:14px;}
QLabel {background:transparent;}
#side, #side QWidget {background:#16253c; color:#ecf3ff;}
#side #caption {color:#9cb1ca; font-size:12px; font-weight:bold;}
#side QTreeWidget, #side QListWidget {border:none; outline:none;}
#side QTreeWidget::item, #side QListWidget::item {height:34px; padding:1px;}
#side QTreeWidget::item:selected, #side QListWidget::item:selected {background:#304763;}
#side QPushButton {border:1px solid #48617c;}
#side QPushButton:hover {background:#304763;}
#title {font-size:22px; font-weight:700;}
#hint {color:#526780; font-size:13px;}
#tag {color:#007764; font-weight:700;}
#question {background:#e2ebff; color:#224781; border-radius:12px; padding:10px 16px;}
QLineEdit, QPushButton, QTableWidget {background:white; border:1px solid #d8dfeb; border-radius:7px; padding:7px 10px;}
QLineEdit:focus {border:1px solid #2367df;}
QPushButton {font-weight:600;}
QPushButton:hover {background:#edf2fa;}
QPushButton:disabled {color:#99a5b4;}
#action {background:#225dd2; color:white; border:none; padding:10px 18px;}
#action:hover {background:#1449b2;}
#ask {font-size:15px; padding:13px;}
QTabWidget::pane, QScrollArea {border:none;}
QTabBar::tab {background:#f6f8fc; padding:8px 15px; color:#64738a;}
QTabBar::tab:selected {color:#2158be; border-bottom:2px solid #225dd2; font-weight:bold;}
QPlainTextEdit {background:#142239; border:none; border-radius:9px; color:#e0edff; padding:12px; font:15px 'Consolas', monospace;}
QHeaderView::section {background:#e5ebf5; padding:8px; border:none; font-weight:bold;}
"""


def label(text, name=""):
    widget = QLabel()
    widget.setTextFormat(Qt.PlainText)
    widget.setText(text)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    if name == "question":
        widget.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return widget


def button(text, callback, primary=False):
    widget = QPushButton(text)
    widget.setCursor(Qt.PointingHandCursor)
    widget.clicked.connect(callback)
    if primary:
        widget.setObjectName("action")
    return widget


class Syntax(QSyntaxHighlighter):
    tokens = re.compile(r"""(?P<string>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|"""
                        r"(?P<keyword>\b(?:def|import|from|as|return|for|in|if|try|except|with|raise|and|not|True|False)\b)|"
                        r"(?P<number>\b\d+\b)|(?P<call>\b\w+(?=\())")
    colors = {"keyword": "#cfa9ff", "string": "#97e7c0",
              "call": "#86c9ff", "number": "#ffc987"}

    def highlightBlock(self, text):
        for match in self.tokens.finditer(text):
            start = len(text[:match.start()].encode("utf-16-le")) // 2
            self.setFormat(start, len(match[0].encode("utf-16-le")) // 2,
                           QColor(self.colors[match.lastgroup]))


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PyNote  ·  파이썬 코드 도우미")
        self.resize(1160, 840)
        self.setMinimumSize(880, 650)
        root = QWidget()
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(268)
        layout.addWidget(side)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(18, 24, 18, 18)
        nav.setSpacing(12)
        brand = label("〉_  PyNote")
        brand.setStyleSheet("color:#94eed7; font-size:24px; font-weight:bold;")
        nav.addWidget(brand)
        nav.addWidget(label("오프라인 파이썬 코드 도우미", "caption"))
        nav.addWidget(button("＋   새 질문", self.home))
        self.project = None
        nav.addWidget(button("내 코드 학습 · 폴더 분석", lambda: self.open_project()))
        nav.addWidget(button("Python 문법 · 코드 수정", lambda: self.edit_python()))
        nav.addWidget(button("오프라인 질문 · 답변", lambda: Reference(self).show()))
        for key in ("selenium", "api", "table"):
            nav.addWidget(button(wf.TOOLS[key], lambda checked, k=key: self.workflow(k)))
        nav.addWidget(label("주제별 예제", "caption"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(15)
        for group in GROUPS:
            parent = QTreeWidgetItem(self.tree, [group])
            for item in TOPICS:
                if item["group"] == group:
                    child = QTreeWidgetItem(parent, [item["title"]])
                    child.setData(0, Qt.UserRole, item)
                    child.setToolTip(0, item["title"])
            parent.setExpanded(group == "크롤링")
        self.tree.itemClicked.connect(self.choose)
        nav.addWidget(self.tree, 3)
        nav.addWidget(label("질문 내역  ·  현재 세션", "caption"))
        self.history = QListWidget()
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.history.setTextElideMode(Qt.ElideRight)
        self.entries = []
        self.history.itemClicked.connect(lambda item: self.restore(self.history.row(item)))
        nav.addWidget(self.history, 2)

        main = QVBoxLayout()
        layout.addLayout(main, 1)
        main.setContentsMargins(24, 20, 30, 22)
        main.setSpacing(12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.scroll = scroll
        main.addWidget(scroll, 1)
        self.ask = QLineEdit()
        self.ask.setObjectName("ask")
        self.ask.setMaxLength(32767)
        self.ask.setPlaceholderText("예: Selenium 대기 방법은?  ·  API 응답을 CSV로 저장해줘")
        self.ask.returnPressed.connect(self.submit)
        bar = QHBoxLayout()
        self.path = ""
        self.attach = button("HTML 열기", self.pick_html)
        bar.addWidget(self.attach)
        bar.addWidget(self.ask)
        bar.addWidget(button("질문하기  ↵", self.submit, True))
        main.addLayout(bar)
        self.home()

    def choose(self, node, column):
        topic = node.data(0, Qt.UserRole)
        if topic:
            self.open_topic(topic)

    def open_project(self, query="", folder=""):
        if self.project is None:
            self.project = ProjectView(self)
        self.project.show()
        self.project.raise_()
        self.project.activateWindow()
        if folder and not self.project.worker:
            self.project.path.setText(folder)
            self.project.query.clear()
            self.project.scan()
        elif query:
            self.project.mode.setCurrentIndex(0)
            self.project.query.setText(query)
            self.project.ask()

    def closeEvent(self, event):
        if self.project and self.project.worker:
            self.project.worker.requestInterruption()
            self.project.status.setText("분석을 취소하고 있습니다. 완료 후 다시 닫으세요.")
            self.project.show()
            event.ignore()
            return
        super().closeEvent(event)

    def reset(self):
        self.active = ""
        self.code = None
        page = QWidget()
        self.panel = QVBoxLayout(page)
        self.panel.setContentsMargins(2, 4, 8, 6)
        self.panel.setSpacing(12)
        self.scroll.setWidget(page)
        self.scroll.verticalScrollBar().setValue(0)

    def home(self):
        self.ask.clear()
        self.set_path("")
        self.history.clearSelection()
        self.tree.clearSelection()
        self.options("", [TOPICS[i] for i in (0, 1, 6, 10, 13)])
        self.ask.setFocus()

    def submit(self):
        text = self.ask.text().strip()
        if not text:
            self.ask.setFocus()
            return
        self.ask.clear()
        if Path(text.strip('"')).is_absolute():
            self.open_project(folder=text.strip('"'))
            return
        if project := re.match(r"^(?:내\s*코드|내\s*폴더|프로젝트|학습한\s*코드|폴더\s*학습)(?:에서|의|를|로)?\s*(.*)", text):
            self.open_project(project[1])
            return
        if text.startswith(("curl ", "https://")):
            self.workflow("api", raw=text)
            return
        if re.search(r"방법|무엇|왜|원인|차이|알려|설명|어떻게|오류|에러|exception|error|\?$", text, re.I):
            from app import guide
            if guide.search(text):
                Reference(self, text).show()
                return
        if re.search(r"문법|콜론|괄호|변수명|코드\s*(수정|분석|검토)|인코딩.*변경|CSV\s*인덱스|API.*(타임아웃|대기).*초|상태\s*검사\s*추가", text, re.I):
            self.edit_python(text)
            return
        if self.active == "api" and re.search("열만|열을|열 추가|전체 열|모든 열|컬럼|칼럼", text):
            self.tabs.setCurrentIndex(1)
            try:
                self.api_data.revise_columns(text)
            except ValueError as error:
                self.status.setText(str(error))
            return
        if self.active == "selenium" and self.designer is not None and (
            wf.intent(text) == "selenium" or re.search(
                r"단계|초|시도|재시도|문구|선택자|검토|검증|확인|추가|삭제|취소|되돌|바꿔|변경|수정|창 |헤드리스|캡처|입력|선택|대기|#[\w-]+", text)
        ):
            self.designer.ask(text)
            return
        if tool := wf.intent(text):
            self.workflow(tool, question=text)
            if tool == "api" and re.search(r"json|csv|표|열\s*선택", text, re.I):
                self.tabs.setCurrentIndex(1)
            return
        if self.path and re.search("표|추출|csv", text, re.I):
            self.workflow("table")
            return
        topics = search(text)
        if not topics:
            from app import guide
            if guide.search(text):
                Reference(self, text).show()
                return
        if len(topics) == 1:
            self.open_topic(topics[0], text)
        else:
            self.options(text, topics)

    def options(self, text, topics):
        self.reset()
        self.panel.addStretch()
        if text:
            self.panel.addWidget(label(text, "question"))
        self.panel.addWidget(label("PYNOTE    /    노코드 작업실", "tag"))
        title = "어떤 방식으로 데이터를 수집할까요?"
        if text:
            title = "원하는 작업을 선택하세요" if topics else "일치하는 예제를 찾지 못했습니다"
        self.panel.addWidget(label(title, "title"))
        self.panel.addWidget(label("화면 조작은 Selenium으로, 공개 JSON 데이터는 API로 시작하세요. 코드 분석과 질문 답변은 PC 안에서 처리합니다.", "hint"))
        shortcuts = QHBoxLayout()
        shortcuts.addWidget(button("Selenium 작업 설계", lambda: self.workflow("selenium"), True))
        shortcuts.addWidget(button("API 호출 · JSON 추출", lambda: self.workflow("api"), True))
        shortcuts.addWidget(button("HTML 표 추출", self.pick_html))
        self.panel.addLayout(shortcuts)
        for topic in topics or [TOPICS[i] for i in (0, 4, 15)]:
            choice = button(f"{topic['group']}     /     {topic['title']}",
                            lambda checked, t=topic: self.open_topic(t, text))
            choice.setStyleSheet("text-align:left; padding:15px;")
            self.panel.addWidget(choice)
        self.panel.addStretch(2)

    def open_topic(self, topic, text=""):
        text = text or topic["title"]
        values = [default for _, default in recipes.FIELDS[topic["id"]]]
        self.entries.insert(0, (topic, text, values))
        self.history.insertItem(0, text)
        self.history.item(0).setToolTip(text)
        self.history.setCurrentRow(0)
        self.restore(0)

    def restore(self, row):
        if isinstance(self.entries[row][0], str):
            tool, path, values = self.entries[row]
            self.set_path(path)
            self.workflow(tool, previous=values)
            return
        self.reset()
        topic, text, self.values = self.entries[row]
        self.key = topic["id"]
        panel = self.panel
        panel.addWidget(label(text, "question"))
        heading = QHBoxLayout()
        heading.addWidget(label(topic["group"] + "   /   " + topic["title"], "title"), 1)
        heading.addWidget(button("공식 문서 ↗", lambda: QDesktopServices.openUrl(QUrl(topic["url"]))))
        panel.addLayout(heading)
        panel.addWidget(label(topic["text"]))
        panel.addWidget(label(topic["note"], "hint"))
        form = QGridLayout()
        self.inputs = []
        for i, (name, _) in enumerate(recipes.FIELDS[self.key]):
            field = QLineEdit(self.values[i])
            field.setMaxLength(512)
            field.setAccessibleName(name)
            field.textChanged.connect(self.refresh)
            self.inputs.append(field)
            col = i % 2 * 2
            form.addWidget(label(name, "hint"), i // 2, col)
            form.addWidget(field, i // 2, col + 1)
            form.setColumnStretch(col + 1, 1)
        panel.addLayout(form)
        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(230)
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.code.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.syntax = Syntax(self.code.document())
        self.tabs.addTab(self.code, "실사용 코드")
        fixture = QPlainTextEdit(recipes.fixture(self.key))
        fixture.setReadOnly(True)
        self.tabs.addTab(fixture, "내장 샘플")
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tabs.addTab(self.table, "실행 결과")
        panel.addWidget(self.tabs, 1)
        self.status = label("", "hint")
        panel.addWidget(self.status)
        actions = QHBoxLayout()
        self.copy = button("코드 복사", self.copy_code)
        self.save = button(".py 저장", self.save_code)
        self.run = button("▶   샘플 실행", self.execute, True)
        actions.addWidget(button("코드 수정", lambda: self.edit_python()))
        actions.addWidget(self.copy)
        actions.addWidget(self.save)
        actions.addStretch()
        actions.addWidget(self.run)
        panel.addLayout(actions)
        self.refresh()

    def refresh(self):
        self.values[:] = [field.text() for field in self.inputs]
        self.tabs.setTabEnabled(2, False)
        if self.tabs.currentIndex() != 1:
            self.tabs.setCurrentIndex(0)
        self.status.setText("샘플 실행은 내장 데이터만 사용합니다. 실제 URL 접속 및 파일 읽기·쓰기는 하지 않습니다.")
        try:
            source = recipes.script(self.key, self.values)
        except ValueError as error:
            source = ""
            self.status.setText(f"입력 확인: {error}")
        self.code.setPlainText(source)
        for action in (self.copy, self.save, self.run):
            action.setEnabled(bool(source))

    def execute(self):
        try:
            frame = recipes.sample(self.key, self.values)
        except KeyError as error:
            self.status.setText(f"열을 찾을 수 없습니다: {error}. 내장 샘플에서 열 이름을 확인하세요.")
            return
        except Exception as error:
            self.status.setText(f"샘플 실행 오류: {str(error)[:200]}")
            return
        self.show_frame(frame)
        self.tabs.setTabEnabled(2, True)
        self.tabs.setCurrentIndex(2)
        self.status.setText(f"내장 샘플 실행 완료  ·  {len(frame)}행  ×  {len(frame.columns)}열"
                            if len(frame) else "조건에 맞는 행이 없습니다. 입력값을 바꿔 보세요.")

    def show_frame(self, frame):
        self.table.setRowCount(len(frame))
        self.table.setColumnCount(len(frame.columns))
        self.table.setHorizontalHeaderLabels(list(map(str, frame.columns)))
        for row, values in enumerate(frame.itertuples(index=False, name=None)):
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem("결측" if pd.isna(value) else str(value)))
        self.table.resizeRowsToContents()

    def set_path(self, path):
        self.path = path
        self.attach.setText("HTML 변경" if path else "HTML 열기")
        self.attach.setToolTip(path)

    def pick_html(self):
        path, _ = QFileDialog.getOpenFileName(self, "HTML 파일 선택", "", "HTML (*.html *.htm)")
        if path:
            self.set_path(path)
            question = self.ask.text()
            tool = wf.intent(question) if question else self.active
            self.workflow("selenium" if tool == "selenium" else "table", question=question)
            self.ask.clear()

    def workflow(self, tool, raw="", previous=None, question=""):
        self.reset()
        self.key = self.active = tool
        settings = previous if previous is not None else wf.options(tool, question)
        if previous is None and tool != "api":
            self.entries.insert(0, (tool, self.path, settings))
            self.history.insertItem(0, wf.TOOLS[tool] + " · " + (Path(self.path).name or "예시"))
            self.history.setCurrentRow(0)
        panel = self.panel
        panel.addWidget(label("노코드 작업실   /   " + wf.TOOLS[tool], "title"))
        self.tabs = QTabWidget()
        self.tabs.setMinimumHeight(230)
        self.code = QPlainTextEdit()
        self.code.setReadOnly(True)
        self.syntax = Syntax(self.code.document())
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setMinimumSectionSize(110)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.status = label("", "hint")
        self.copy = button("코드 복사", self.copy_code)
        self.save = button(".py 저장", self.save_code)
        self.export = button("CSV 저장", self.save_csv, True)
        actions = QHBoxLayout()
        actions.addWidget(button("코드 수정", lambda: self.edit_python()))
        for action in (self.copy, self.save, self.export):
            actions.addWidget(action)
            action.setEnabled(False)
        self.export.setVisible(tool == "table")
        if tool != "api":
            self.tabs.addTab(self.table, "표 미리보기" if tool == "table" else "자동 검토 · 정적 HTML")
        self.tabs.addTab(self.code, "파이썬 코드")
        controls = QHBoxLayout()
        if tool == "api":
            self.api_url = None
            self.api_data = ApiData(self.api_changed)
            self.tabs.addTab(self.api_data, "JSON 응답 → CSV")
            panel.addWidget(label("공개 JSON API의 HTTPS 주소 또는 cURL (bash) GET을 넣으세요. "
                                  "비밀값은 붙여넣지 마세요. 브라우저 헤더는 제외하고 URL과 지원 쿼리만 변환합니다."))
            self.paste = QPlainTextEdit()
            self.paste.setPlaceholderText("curl '" + wf.PUBLIC + "'")
            self.paste.setMaximumHeight(85)
            panel.addWidget(self.paste)
            controls.addWidget(button("예시 입력", lambda: self.paste.setPlainText(wf.PUBLIC)))
            controls.addWidget(button("Python으로 변환", self.convert_request, True))
        else:
            panel.addWidget(label(self.path or "예시 HTML 사용 중 · 아래 HTML 열기로 내 파일을 선택하세요.", "tag"))
            if tool == "table":
                self.tables = QComboBox()
                controls.addWidget(self.tables, 1)
                panel.addWidget(label("표를 선택하면 전체 CSV와 같은 작업을 반복할 수 있는 파이썬 코드가 준비됩니다."))
            else:
                panel.addWidget(label("단계를 선택해 수정하거나 아래에 요청하세요. 실행할 때는 신뢰하는 HTML만 사용하세요.", "hint"))
                self.designer = None
        panel.addLayout(controls)
        panel.addWidget(self.tabs, 1)
        panel.addWidget(self.status)
        panel.addLayout(actions)
        if tool == "api":
            self.paste.textChanged.connect(self.api_dirty)
            self.paste.setPlainText(raw or wf.PUBLIC)
            self.convert_request()
            return
        self.settings = settings
        try:
            if tool == "table":
                self.frames = wf.extract(wf.load_html(self.path))
                for i, df in enumerate(self.frames, 1):
                    self.tables.addItem(f"표 {i}   ·   {len(df)}행 × {len(df.columns)}열   ·   {str(df.columns[0])[:40]}")
                index = settings.get("index", 0)
                self.tables.setCurrentIndex(index if index < len(self.frames) else -1)
                self.tables.currentIndexChanged.connect(self.preview_table)
                if index < len(self.frames):
                    self.preview_table()
                else:
                    self.status.setText(f"표가 {len(self.frames)}개입니다. 목록에서 다시 선택하세요.")
            else:
                self.designer = Designer(settings, self.path, self.plan_output)
                controls.addWidget(self.designer)
                self.selector = self.designer.selector
                self.expected = self.designer.expected
                if question:
                    self.designer.ask(question)
        except Exception as error:
            self.status.setText(f"HTML 확인 필요: {str(error)[:200]}")

    def invalidate(self):
        self.code.clear()
        self.copy.setEnabled(False)
        self.save.setEnabled(False)
        self.status.setText("입력 후 Python으로 변환을 누르세요.")

    def generated(self, source, message):
        self.code.setPlainText(source)
        self.copy.setEnabled(True)
        self.save.setEnabled(True)
        self.status.setText(message)

    def convert_request(self):
        raw = self.paste.toPlainText()
        self.paste.clear()
        self.invalidate()
        try:
            url = wf.public_url(raw)
            self.paste.setPlainText(url)
            self.api_url = url
            self.api_changed()
            self.tabs.setCurrentIndex(0)
        except ValueError as error:
            self.status.setText(str(error))

    def api_dirty(self):
        self.api_url = None
        self.invalidate()

    def api_changed(self):
        if not self.api_url:
            return
        try:
            source = self.api_data.generate(self.api_url)
            self.generated(source, "코드 생성 완료 · 실제 요청은 보내지 않았습니다. JSON 응답 탭에서 예시를 분석할 수 있습니다.")
        except ValueError as error:
            self.invalidate()
            self.status.setText(str(error))

    def preview_table(self):
        index = self.tables.currentIndex()
        self.settings["index"] = index
        self.show_frame(self.frames[index].head(100))
        self.generated(wf.generate("table", self.path, index), "처음 100행까지 표시합니다. CSV는 모든 행을 UTF-8 BOM으로 저장합니다.")
        self.export.setEnabled(True)

    def save_csv(self):
        index = self.tables.currentIndex()
        path, _ = QFileDialog.getSaveFileName(self, "새 CSV 저장", f"table_{index+1}.csv", "CSV (*.csv)")
        if path:
            try:
                wf.export_csv(self.frames[index], path)
                self.status.setText(f"{len(self.frames[index])}행 저장 완료: {path}")
            except FileExistsError:
                self.status.setText("같은 이름의 파일이 있습니다. 새 이름으로 저장하세요.")
            except OSError as error:
                self.status.setText(f"저장 실패: {error}")

    def plan_output(self, checks, code, errors):
        self.show_frame(pd.DataFrame(checks))
        if errors:
            self.invalidate()
            self.status.setText(f"{errors}개 단계의 입력을 수정하세요. 자동 검토 탭에서 원인을 확인하세요.")
        else:
            self.generated(code, f"{len(checks)}단계 · 문법 통과 · Chrome 미실행 · " + ("저장 시 das_common.py 포함" if "from das_common import" in code else "독립 Selenium"))

    def edit_python(self, request=""):
        source = ""
        if self.code is not None:
            source = self.code.toPlainText()
        editor = PythonEditor(source)
        editor.setParent(self, Qt.Window)
        editor.setAttribute(Qt.WA_DeleteOnClose)
        editor.setWindowTitle("PyNote · Python 문법 검사 및 수정")
        editor.resize(1050, 720)
        if request:
            editor.request.setText(request)
            if source:
                editor.propose()
        editor.show()

    def copy_code(self):
        QApplication.clipboard().setText(self.code.toPlainText())
        self.status.setText("실사용 코드를 복사했습니다.")

    def save_code(self):
        name = "check_page" if self.key == "selenium" else self.key
        path, _ = QFileDialog.getSaveFileName(self, "파이썬 코드 저장", name+".py", "Python (*.py)")
        if path:
            try:
                if self.key == "selenium":
                    save_pair(path, self.code.toPlainText())
                else:
                    Path(path).write_text(self.code.toPlainText(), encoding="utf-8")
                self.status.setText(f"저장 완료: {path}")
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "저장 실패", str(error))


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Malgun Gothic" if sys.platform == "win32" else "Noto Sans CJK KR"))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    window = Window()
    window.show()
    if "--smoke-test" in sys.argv:
        for tool in wf.TOOLS:
            window.workflow(tool)
            app.processEvents()
            if not window.code.toPlainText():
                return 1
        for topic in TOPICS:
            window.open_topic(topic)
            app.processEvents()
            window.execute()
            if not window.code.toPlainText() or not window.tabs.isTabEnabled(2):
                return 1
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
