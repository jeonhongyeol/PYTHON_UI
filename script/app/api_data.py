"""공개 API 응답 예시를 오프라인에서 표로 변환한다."""

import csv
import json
import re
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QPlainTextEdit, QPushButton, QSizePolicy, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from app import workflows


EXAMPLE = """{"data": {"items": [{"상품": "연필", "가격": 1000},
                     {"상품": "노트", "가격": 5000}]}, "tags": ["문구", "학용품"]}"""
MAX_BYTES = 5_000_000
PREVIEW = 50


def _lists(node, path=()):
    if isinstance(node, list):
        yield path, node
    elif isinstance(node, dict):
        for key, child in node.items():
            yield from _lists(child, (*path, key))


def _cell(value):
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return _cell(value)


def _write(rows, columns, filename):
    with open(filename, "x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(map(_safe, columns))
        for row in rows:
            writer.writerow(_safe(row.get(key)) for key in columns)


def _invalid_number(_):
    raise ValueError("JSON 숫자 형식이 아닙니다.")


class ApiData(QWidget):
    def __init__(self, on_change):
        super().__init__()
        self.on_change = on_change
        self.candidates = []
        self.rows = []
        self.error = ""
        self.setFixedHeight(290)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.source = QPlainTextEdit()
        self.source.setFixedHeight(62)
        self.source.setStyleSheet("padding:5px;")
        self.source.setPlaceholderText("선택 사항 · 공개 JSON 응답 붙여넣기")
        layout.addWidget(self.source)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.open_file = QPushButton("JSON 열기")
        self.example = QPushButton("예시")
        self.save = QPushButton("CSV 저장")
        self.save.setEnabled(False)
        for button in (self.open_file, self.example, self.save):
            actions.addWidget(button)

        paths = QHBoxLayout()
        layout.addLayout(paths)
        paths.addWidget(QLabel("목록 경로"))
        self.paths = QComboBox()
        self.paths.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        paths.addWidget(self.paths, 1)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        self.columns = QListWidget()
        self.columns.setAccessibleName("저장할 열 선택")
        self.columns.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.columns.setTextElideMode(Qt.ElideNone)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setStyleSheet("QTableWidget, QHeaderView::section {padding:2px;}")
        for widget, stretch in ((self.columns, 1), (self.table, 3)):
            widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            body.addWidget(widget, stretch)
        self.status = QLabel("JSON 예시에서 저장할 열을 선택하세요.")
        self.status.setObjectName("hint")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        layout.addWidget(self.status)

        self.open_file.clicked.connect(self._open)
        self.example.clicked.connect(lambda: self.source.setPlainText(EXAMPLE))
        self.save.clicked.connect(self._save)
        self.source.textChanged.connect(self._parse)
        self.paths.currentIndexChanged.connect(self._select)
        self.columns.itemChanged.connect(self._preview)

    def revise_columns(self, question):
        """Only apply explicit quoted column requests to the current JSON example."""
        names = re.findall(r"""['"“]([^'"”]+)['"”]""", question)
        if not names and not re.search("모든 열|전체 열", question):
            raise ValueError("예: '상품'과 '가격' 열만 남겨줘")
        items = [self.columns.item(i) for i in range(self.columns.count())]
        available = {item.data(Qt.UserRole) for item in items}
        if not available:
            raise ValueError("JSON 응답을 먼저 넣으세요.")
        if not set(names) <= available:
            raise ValueError("목록에 없는 열이 있습니다. 열 이름과 대소문자를 확인하세요.")
        if not names:
            wanted = available
        elif re.search("제외|빼|삭제|제거", question):
            wanted = set(self.selected) - set(names)
        elif "추가" in question:
            wanted = set(self.selected) | set(names)
        else:
            wanted = set(names)
        if not wanted:
            raise ValueError("한 개 이상의 열을 남겨야 합니다.")
        with QSignalBlocker(self.columns):
            for item in items:
                item.setCheckState(Qt.Checked if item.data(Qt.UserRole) in wanted else Qt.Unchecked)
        self._preview()

    def _open(self):
        path, _ = QFileDialog.getOpenFileName(self, "JSON 파일 선택", "", "JSON (*.json)")
        if not path:
            return
        try:
            with Path(path).open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("5 MB 이하의 JSON을 선택하세요.")
            text = data.decode("utf-8-sig")
            if not text.strip():
                raise ValueError("빈 JSON 파일입니다.")
        except (OSError, UnicodeError):
            self.status.setText("UTF-8 JSON 파일을 열 수 없습니다.")
        except ValueError as exc:
            self.status.setText(str(exc))
        else:
            self.source.setPlainText(text)

    def _parse(self):
        text = self.source.toPlainText().strip()
        self.error = ""
        self.single = False
        self.candidates.clear()
        with QSignalBlocker(self.paths):
            self.paths.clear()
            if text:
                try:
                    if len(text.encode()) > MAX_BYTES:
                        raise ValueError
                    doc = json.loads(text, parse_constant=_invalid_number)
                    # 잘못된 유니코드 이스케이프와 무한대는 CSV로 쓰기 전에 거른다.
                    json.dumps(doc, ensure_ascii=False, allow_nan=False).encode()
                    for path, rows in _lists(doc):
                        if len(self.candidates) >= 256:
                            raise ValueError
                        self.candidates.append((path, rows))
                        name = "$" + "".join(f"[{json.dumps(k, ensure_ascii=False)}]" for k in path)
                        self.paths.addItem(f"{name} · {len(rows)}행")
                    if not self.candidates and isinstance(doc, dict) and doc:
                        self.single = True
                        self.candidates.append(((), [doc]))
                        self.paths.addItem("$ · 단일 객체")
                    if not self.candidates:
                        self.error = "JSON 목록 또는 객체를 넣으세요."
                    else:
                        self.paths.setCurrentIndex(next(
                            (i for i, (_, rows) in enumerate(self.candidates) if rows), 0))
                except (ValueError, RecursionError):
                    self.candidates.clear()
                    self.paths.clear()
                    self.error = "JSON 형식 또는 크기(5 MB, 목록 256개)를 확인하세요."
        self._select(self.paths.currentIndex())

    def _select(self, index):
        self.rows = []
        with QSignalBlocker(self.columns):
            self.columns.clear()
            if index >= 0:
                self.error = ""
                _, values = self.candidates[index]
                keys = {}
                for value in values:
                    row = value if isinstance(value, dict) else {"값": value}
                    self.rows.append(row)
                    keys.update(row)
                    if len(keys) > 256:
                        break
                if not keys:
                    self.error = "선택한 목록에 데이터가 없습니다."
                elif len(keys) > 256 or len(keys) * len(values) > 500_000:
                    self.error = "표가 너무 큽니다. 더 작은 예시를 넣으세요."
                else:
                    for key in keys:
                        item = QListWidgetItem(key or "(빈 이름)", self.columns)
                        item.setData(Qt.UserRole, key)
                        item.setCheckState(Qt.Checked)
        self._preview()

    def _preview(self):
        self.selected = [
            item.data(Qt.UserRole) for item in
            (self.columns.item(i) for i in range(self.columns.count()))
            if item.checkState() == Qt.Checked
        ]
        self.table.clear()
        self.table.setColumnCount(len(self.selected))
        self.table.setHorizontalHeaderLabels(self.selected)
        self.table.setRowCount(min(PREVIEW, len(self.rows)) if self.selected else 0)
        for i in range(self.table.rowCount()):
            for j, key in enumerate(self.selected):
                self.table.setItem(i, j, QTableWidgetItem(_cell(self.rows[i].get(key))))
        self.save.setEnabled(bool(self.selected))
        if self.selected:
            self.status.setText(f"열 {len(self.selected)}개 선택 · {self.table.rowCount()}/{len(self.rows)}행 미리보기")
        else:
            self.status.setText(self.error or ("열을 선택하세요." if self.rows else "공개 JSON 응답 예시를 넣으세요."))
        self.on_change()

    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "새 CSV 저장", "api.csv", "CSV (*.csv)")
        if path:
            try:
                _write(self.rows, self.selected, path)
            except FileExistsError:
                self.status.setText("파일이 이미 있습니다. 새 이름을 지정하세요.")
            except (OSError, UnicodeError):
                self.status.setText("CSV 저장 실패 · 경로와 데이터를 확인하세요.")
            else:
                self.status.setText(f"{len(self.rows)}행 저장 완료")

    def generate(self, url: str) -> str:
        if self.error:
            raise ValueError(self.error)
        if not self.candidates:
            return workflows.generate("api", url=url)
        if not self.selected:
            raise ValueError("열을 선택하세요.")
        path, _ = self.candidates[self.paths.currentIndex()]
        url = workflows.public_url(url)
        if url == workflows.PUBLIC and self.source.toPlainText() == EXAMPLE:
            fetch = f"# 내장 예시 전용 · 네트워크를 사용하지 않습니다.\ndata = json.loads({EXAMPLE!r})"
        else:
            fetch = f"""url = {url!r}
response = requests.get(url, timeout=15)
response.raise_for_status()
data = response.json()"""
        return f'''import csv
import json
import requests

path = {path!r}
columns = {self.selected!r}

{fetch}
for key in path:
    if not isinstance(data, dict) or key not in data:
        raise ValueError(f"응답에 {{key}} 키가 없습니다. JSON 예시와 실제 응답 구조를 비교하세요.")
    data = data[key]
rows = {"[data]" if self.single else "data"}
if not isinstance(rows, list):
    raise ValueError("선택한 경로가 목록이 아닙니다.")


def safe(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
    return json.dumps(value, ensure_ascii=False)


with open("api.csv", "x", encoding="utf-8-sig", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(map(safe, columns))
    for value in rows:
        row = value if isinstance(value, dict) else {{"값": value}}
        writer.writerow(safe(row.get(key)) for key in columns)
'''
