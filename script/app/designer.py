import re
from dataclasses import replace
from pathlib import Path

from bs4 import BeautifulSoup
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

from app import workflows
from app.plan import LABELS, VALUES, Plan, Step, render, review, revise


def ensure_common(path):
    """Never silently replace a user's own common library."""
    path = Path(path)
    if path.stem.lower() in {"das_common", "selenium"}:
        raise ValueError("실행 파일은 check_page.py 같은 별도 이름으로 저장하세요.")
    module = path.with_name("das_common.py")
    content = (Path(__file__).resolve().parent.parent / "das_common.py").read_bytes()
    if module.exists():
        if module.read_bytes() != content:
            raise ValueError("다른 das_common.py가 있습니다. 원본을 보호하려면 빈 폴더를 선택하세요.")
    else:
        with module.open("xb") as stream:
            stream.write(content)


def save_pair(path, source):
    if not source.startswith("# standalone selenium"):
        ensure_common(path)
    Path(path).write_text(source, encoding="utf-8")


class Designer(QWidget):
    def __init__(self, settings, path, output):
        super().__init__()
        self.settings = settings
        self.path = path
        self.output = output
        self.undo = []
        self.loading = False
        self.soup = BeautifulSoup(workflows.load_html(path), "html.parser")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        layout.addLayout(top)
        top.addWidget(QLabel("자동 계획"))
        for title, key in [("＋ 단계", "add"), ("↑", "up"), ("↓", "down"),
                           ("삭제", "delete"), ("되돌리기", "undo")]:
            btn = QPushButton(title)
            btn.clicked.connect(lambda checked, cmd=key: self.change(cmd))
            top.addWidget(btn)
        top.addStretch()
        self.timeout = QSpinBox()
        self.timeout.setRange(1, 120)
        self.timeout.setSuffix("초")
        self.retry = QSpinBox()
        self.retry.setRange(1, 5)
        self.retry.setSuffix("회")
        self.headless = QCheckBox("창 숨김")
        for text, field in [("대기", self.timeout), ("시도", self.retry)]:
            top.addWidget(QLabel(text))
            top.addWidget(field)
        top.addWidget(self.headless)
        self.rows = QListWidget()
        self.rows.setFixedHeight(100)
        layout.addWidget(self.rows)
        fields = QHBoxLayout()
        layout.addLayout(fields)
        self.action = QComboBox()
        self.action.addItems(list(LABELS.values()))
        fields.addWidget(self.action)
        self.choices = QComboBox()
        self.choices.setEditable(True)
        self.choices.setInsertPolicy(QComboBox.NoInsert)
        self.choices.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.selector = self.choices.lineEdit()
        self.selector.setMaxLength(256)
        self.selector.setPlaceholderText("CSS 선택자")
        suggestions = {}
        for tag in self.soup.find_all(True, limit=1000):
            if re.fullmatch(r"[a-zA-Z_][\w-]*", tag.get("id", "")):
                suggestions["#" + tag["id"]] = None
            if tag.name in {"table", "h1", "p", "a", "button", "form", "input", "select", "textarea"}:
                suggestions[tag.name] = None
        self.choices.addItems(list(suggestions)[:100])
        fields.addWidget(self.choices, 1)
        self.expected = QLineEdit()
        self.expected.setMaxLength(1000)
        fields.addWidget(self.expected, 1)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.rows.currentRowChanged.connect(self.select)
        for signal in (self.selector.textChanged, self.expected.textChanged, self.timeout.valueChanged,
                       self.retry.valueChanged, self.headless.toggled, self.action.currentIndexChanged):
            signal.connect(self.edit)
        first = Step(selector=self.selector.text() or "body")
        self.show_plan(settings.get("plan", Plan((first,))), settings.get("row", 0))

    def show_plan(self, plan, row):
        self.loading = True
        self.plan = plan
        self.rows.clear()
        self.rows.addItems([f"{i}.  {step.title()}" for i, step in enumerate(plan.steps, 1)])
        self.rows.setCurrentRow(row)
        self.timeout.setValue(plan.timeout)
        self.retry.setValue(plan.retry)
        self.headless.setChecked(plan.headless)
        self.loading = False
        self.select(row)
        self.update_source()

    def select(self, row):
        if self.loading or row < 0:
            return
        self.loading = True
        self.row = self.settings["row"] = row
        step = self.plan.steps[row]
        self.action.setCurrentText(LABELS[step.action])
        self.selector.setText(step.selector)
        self.expected.setText(step.value)
        self.value_state(step.action)
        self.loading = False

    def value_state(self, action):
        self.expected.setEnabled(action in VALUES)
        hint = {"validate_element": "포함 문구 (선택)", "select_dropdown_by_index": "0부터 · 마지막 -1"}
        self.expected.setPlaceholderText(hint.get(action, "입력값" if action in VALUES else "값 필요 없음"))

    def remember(self):
        self.undo.append((self.plan, self.row))
        self.undo = self.undo[-100:]

    def edit(self):
        if self.loading:
            return
        self.remember()
        steps = list(self.plan.steps)
        action = list(LABELS)[self.action.currentIndex()]
        self.value_state(action)
        step = Step(action, self.selector.text().strip(), self.expected.text() if action in VALUES else "")
        steps[self.row] = step
        self.rows.item(self.row).setText(f"{self.row+1}.  {step.title()}")
        self.plan = Plan(tuple(steps), self.timeout.value(), self.retry.value(), self.headless.isChecked(), self.plan.common)
        self.update_source()

    def change(self, cmd):
        if cmd == "undo":
            if self.undo:
                self.show_plan(*self.undo.pop())
            else:
                self.message.setText("되돌릴 변경이 없습니다.")
            return
        row = self.row
        steps = list(self.plan.steps)
        if cmd == "add" and len(steps) < 50:
            steps.insert(row+1, Step(selector=steps[row].selector))
            row += 1
        elif cmd == "delete" and len(steps) > 1:
            steps.pop(row)
            row = min(row, len(steps)-1)
        elif cmd in ("up", "down"):
            other = row + (1 if cmd == "down" else -1)
            if not 0 <= other < len(steps):
                return
            steps[row], steps[other] = steps[other], steps[row]
            row = other
        else:
            self.message.setText("계획은 1~50단계로 구성하세요.")
            return
        self.remember()
        self.show_plan(replace(self.plan, steps=tuple(steps)), row)

    def ask(self, text):
        if text.strip() in ("취소", "되돌리기", "되돌려줘"):
            self.change("undo")
            return
        if text.strip() in ("검토", "검토해줘", "코드 검토", "계획 검토"):
            self.update_source()
            return
        try:
            plan, row = revise(self.plan, text, self.row)
        except ValueError as error:
            self.message.setText(f"수정하지 않았습니다. {error}")
            return
        self.remember()
        self.show_plan(plan, row)
        self.message.setText(f"요청 반영 · {row+1}단계 선택 중  |  {text[:100]}")

    def update_source(self):
        self.settings["plan"] = self.plan
        self.message.setText("예: 1단계 문구를 '상품'으로 변경  ·  대기 15초  ·  #title 캡처 추가")
        checks = []
        errors = 0
        for i, step in enumerate(self.plan.steps, 1):
            try:
                result, note = review(step, self.soup)
            except Exception as error:
                result, note = "수정 필요", str(error)[:150]
                errors += 1
            checks.append({"검토 결과": result, "단계": f"{i}. {LABELS[step.action]}", "내용": note})
        code = "" if errors else render(self.plan, self.path, workflows.EXAMPLE)
        self.output(checks, code, errors)
