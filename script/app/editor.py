"""PySide6 editor; the standalone rules also run on headless Linux."""
import re
import tokenize
from pathlib import Path
from app.crawl_review import Program
from app.edit_rules import EXAMPLES, FILTER, LIMIT, diagnosis, source_encoding, suggest, syntax_error
from PySide6.QtCore import QIODevice, QSaveFile, Qt, QTimer, QStringListModel, QStandardPaths
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QCompleter, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
)


class CompletingText(QPlainTextEdit):
    def __init__(self, source):
        super().__init__(source)
        self.assistant = None
        self.menu = QCompleter(self)
        self.menu.setWidget(self)
        self.model = QStringListModel(self)
        self.menu.setModel(self.model)
        self.menu.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        self.menu.activated[str].connect(self.accept_choice)

    def keyPressEvent(self, event):
        if self.menu.popup().isVisible() and event.key() in (Qt.Key_Return, Qt.Key_Enter,
                                                             Qt.Key_Escape, Qt.Key_Tab, Qt.Key_Backtab):
            event.ignore()
            return
        if event.key() == Qt.Key_Space and event.modifiers() & Qt.ControlModifier:
            self.complete(True)
            return
        super().keyPressEvent(event)
        if self.assistant and (event.text() or event.key() == Qt.Key_Backspace):
            self.complete()

    def complete(self, force=False):
        if not self.assistant:
            return
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.StartOfBlock, QTextCursor.KeepAnchor)
        match = re.search(r"[\w.]+$", cursor.selectedText())
        prefix = match[0] if match else ""
        if not force and ("." not in prefix and len(prefix) < 2 or not prefix):
            self.menu.popup().hide()
            return
        self.proposals = self.assistant.complete(prefix, self.toPlainText())
        self.prefix = prefix.split(".")[-1]
        self.model.setStringList([f"{c.text}   ·   {c.reference}   ({c.uses}회)" for c in self.proposals])
        if not self.proposals:
            self.menu.popup().hide()
            return
        self.menu.popup().setCurrentIndex(self.menu.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(min(680, max(self.width(), 360)))
        self.menu.complete(rect)

    def accept_choice(self, item):
        if item not in self.model.stringList():
            return
        choice = self.proposals[self.model.stringList().index(item)]
        cursor = self.textCursor()
        if self.prefix:
            cursor.movePosition(QTextCursor.Left, QTextCursor.KeepAnchor, len(self.prefix))
        if cursor.selectedText() == self.prefix:
            cursor.insertText(choice.text)
            self.setTextCursor(cursor)


class PythonEditor(QWidget):
    def __init__(self, initial_source="", catalogue=None):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        def button(bar, title, action):
            btn = QPushButton(title)
            btn.clicked.connect(action)
            bar.addWidget(btn)
            return btn

        def label(text, style="hint"):
            item = QLabel()
            item.setTextFormat(Qt.PlainText)
            item.setObjectName(style)
            item.setWordWrap(True)
            item.setText(text)
            return item

        tools = QHBoxLayout()
        layout.addLayout(tools)
        self.filename = label("새 문서", "tag")
        tools.addWidget(self.filename, 1)
        button(tools, ".py 열기", self.open_file)
        self.source = CompletingText(initial_source)
        self.catalogue = catalogue
        self.generated_common = initial_source.startswith("from das_common import das_common\n")
        self.source.setPlaceholderText("파일을 열거나 코드를 붙여넣으세요. 입력한 코드는 실행하지 않습니다.")
        button(tools, "붙여넣기", self.source.paste)
        button(tools, "크롤링 분석", self.analyze)
        button(tools, "오프라인 질문", self.ask_guide)
        button(tools, "다른 이름으로 저장", self.save_as)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        split = QSplitter()
        layout.addWidget(split, 1)
        self.status = label("")
        self.after_status = label("")
        for title, editor, status in (("현재 코드", self.source, self.status),
                                      ("수정 후 · 미리보기", self.preview, self.after_status)):
            pane = QWidget()
            column = QVBoxLayout(pane)
            column.setContentsMargins(0, 0, 0, 0)
            column.addWidget(label(title, "tag"))
            editor.setLineWrapMode(QPlainTextEdit.NoWrap)
            editor.setTabStopDistance(editor.fontMetrics().horizontalAdvance(" ") * 4)
            column.addWidget(editor, 1)
            column.addWidget(status)
            split.addWidget(pane)
        split.setChildrenCollapsible(False)
        self.after = split.widget(1)
        self.after.hide()
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMaximumHeight(155)
        self.report.setStyleSheet("background:#edf3fc; color:#203653; font-size:14px;")
        layout.addWidget(self.report)
        self.chat = QPlainTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setMaximumHeight(170)
        self.chat.setStyleSheet("background:#e8f6f3; color:#164c46; font-size:14px;")
        self.chat.hide()
        layout.addWidget(self.chat)
        self.context = label("")
        project_bar = QHBoxLayout()
        project_bar.addWidget(self.context, 1)
        button(project_bar, "폴더 다시 연결", self.connect_project)
        button(project_bar, "자동완성", self.complete)
        button(project_bar, "대화 지우기", self.clear_chat)
        layout.addLayout(project_bar)
        self.connect_project()
        examples = QComboBox()
        examples.addItems(EXAMPLES)
        examples.setPlaceholderText("사용 예시 선택")
        examples.setCurrentIndex(-1)
        layout.addWidget(examples)
        self.request = QLineEdit()
        self.request.setPlaceholderText("예: click_element 어디서 호출해?  ·  그 함수 인자는?  ·  기존 코드처럼 #show 클릭 추가")
        examples.textActivated.connect(self.request.setText)
        self.request.returnPressed.connect(self.propose)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        bar.addWidget(self.request, 1)
        button(bar, "질문 · 수정", self.propose).setObjectName("action")
        self.apply_button = button(bar, "적용", self.apply)
        self.cancel_button = button(bar, "취소", self.cancel)
        self.note = label("")
        layout.addWidget(self.note)
        self.timer = QTimer(self, singleShot=True, interval=220)
        self.timer.timeout.connect(self.check)
        self.source.textChanged.connect(self.changed)
        self.request.textChanged.connect(self.cancel)
        self.cancel()
        self.check()
        self.analyze()

    def connect_project(self):
        from app.assistant import LocalAssistant
        from app.project import Catalogue
        if self.catalogue is None:
            path = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation),
                        "PyNote", "catalogue.db")
            if path.exists():
                self.catalogue = Catalogue(path)
        root = self.catalogue.root() if self.catalogue else None
        self.source.assistant = LocalAssistant(self.catalogue) if root else None
        if root and not (self.source.assistant.definitions or self.source.assistant.calls):
            self.context.setText("추천할 함수가 없습니다. 내 코드 학습에서 분석 · 갱신 후 다시 연결하세요.")
        else:
            self.context.setText(f"내 코드 · {root.name}  |  Ctrl+Space로 자동완성" if root
                                 else "메인 화면에서 내 코드 학습 후 폴더를 다시 연결하세요.")
        self.clear_chat()

    def complete(self):
        self.source.setFocus()
        self.source.complete(True)

    def clear_chat(self):
        self.chat.clear()
        self.chat.hide()
        if self.source.assistant:
            self.source.assistant.focus = None

    def reply(self, answer):
        self.chat.appendPlainText(f"나  ·  {self.request.text()}\nPyNote  ·  {answer}\n")
        self.chat.show()

    def check(self):
        self.status.setText(diagnosis(self.source.toPlainText()))

    def changed(self):
        self.cancel()
        self.report.hide()
        self.status.setText("문법 검사 중…")
        self.timer.start()

    def analyze(self):
        source = self.source.toPlainText()
        if not source.strip():
            self.report.hide()
            return
        try:
            if len(source.encode()) > LIMIT:
                raise ValueError("2 MB 이하의 코드만 분석합니다.")
            text = diagnosis(source) if syntax_error(source) else Program(source).summary()
        except (ValueError, RecursionError, SyntaxError, OverflowError) as error:
            text = f"분석 실패: {error}"
        self.report.setPlainText(text)
        self.report.show()

    def ask_guide(self):
        from app.reference import Reference
        query = self.request.text().strip()
        if query in EXAMPLES or re.search("코드\\s*(분석|수정)", query):
            query = ""
        Reference(self, query).show()

    def cancel(self):
        self.after.hide()
        self.preview.clear()
        self.apply_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.note.setText("규칙 기반 수정 · 적용 전에는 현재 코드가 바뀌지 않습니다.")

    def propose(self):
        self.cancel()
        question = self.request.text().strip()
        assistant = self.source.assistant
        if assistant and re.search("오타|기존.*타임아웃|프로젝트.*타임아웃", question):
            try:
                text, reason = assistant.adapt(self.source.toPlainText(), question)
                self.reply(reason)
                self.show_proposal(text)
            except (ValueError, SyntaxError, OSError, RecursionError) as error:
                self.reply(f"수정하지 않았습니다. {error}")
            return
        insert = re.search("추가|삽입|완성", question) and not re.search("상태|인덱스|콜론|괄호", question)
        if assistant and not re.search("변수명|타임아웃|대기.*초|인증서|선택자.*변경|인코딩|인덱스|상태 검사|문법|괄호|콜론", question):
            try:
                if insert:
                    line = self.source.textCursor().blockNumber()+1
                    text, reason = assistant.insert(self.source.toPlainText(), question, line)
                    self.reply(reason)
                    self.show_proposal(text)
                    return
                if re.search("내 코드|프로젝트|어디|인자|매개|호출|사용법|예시|그 함수|정의", question) or assistant.resolve(question):
                    self.reply(assistant.answer(question))
                    return
            except (ValueError, SyntaxError, OSError, RecursionError) as error:
                self.reply(f"수정하지 않았습니다. {error}")
                return
        if re.search(r"방법|원인|왜|어떻게|알려|\?$", self.request.text()):
            self.ask_guide()
            return
        if re.search("분석|검토|설명", self.request.text()):
            self.analyze()
            return
        try:
            text = suggest(self.source.toPlainText(), self.request.text())
        except (ValueError, SyntaxError, tokenize.TokenError, RecursionError, OverflowError) as exc:
            self.note.setText(str(exc))
            return
        self.reply("수정안을 만들었습니다. 변경 전후를 확인한 뒤 적용하세요.")
        self.show_proposal(text)

    def show_proposal(self, text):
        self.preview.setPlainText(text)
        self.after_status.setText(diagnosis(text))
        self.after.show()
        self.apply_button.setEnabled(True)
        self.cancel_button.setEnabled(True)
        self.note.setText("전체 문서에 적용됩니다. 같은 이름은 범위를 구분하지 않으니 변경 내용을 확인하세요.")

    def apply(self):
        if self.apply_button.isEnabled():
            cursor = self.source.textCursor()
            cursor.select(QTextCursor.Document)
            cursor.insertText(self.preview.toPlainText())
            self.analyze()
            self.note.setText("적용했습니다. Ctrl+Z로 되돌릴 수 있습니다.")

    def closeEvent(self, event):
        if self.source.document().isModified() and QMessageBox.question(
            self, "편집기 닫기", "저장하지 않은 변경 내용을 버릴까요?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        ) != QMessageBox.Yes:
            event.ignore()
            return
        event.accept()

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Python 파일 열기", "", FILTER)
        if not path:
            return
        try:
            if Path(path).suffix.lower() != ".py":
                raise ValueError(".py 파일을 선택하세요.")
            with open(path, "rb") as file:
                data = file.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError("2 MB 이하의 파일을 선택하세요.")
            text = data.decode(source_encoding(data))
        except (OSError, ValueError, SyntaxError) as exc:
            self.note.setText(f"열기 실패: {exc}")
            return
        if self.source.document().isModified() and QMessageBox.question(
            self, "파일 열기", "저장하지 않은 변경 내용을 버리고 열까요?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        ) != QMessageBox.Yes:
            return
        self.source.setPlainText(text)
        self.generated_common = False
        self.filename.setText(Path(path).name)
        self.analyze()

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(self, "현재 코드 저장", "edited.py", FILTER)
        if not path:
            return
        if not path.lower().endswith(".py"):
            path += ".py"
            if Path(path).exists() and QMessageBox.question(
                self, "저장", f"{Path(path).name} 파일을 덮어쓸까요?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No
            ) != QMessageBox.Yes:
                return
        try:
            text = self.source.toPlainText()
            data = text.encode(source_encoding(text.encode()))
            if self.generated_common:
                from app.designer import ensure_common
                ensure_common(path)
            file = QSaveFile(path)
            if not file.open(QIODevice.WriteOnly) or file.write(data) != len(data) or not file.commit():
                raise OSError(file.errorString())
        except (OSError, ValueError, SyntaxError) as exc:
            self.note.setText(f"저장 실패: {exc}")
            return
        self.source.document().setModified(False)
        self.filename.setText(Path(path).name)
        self.note.setText(f"현재 코드 저장 완료: {path}")
