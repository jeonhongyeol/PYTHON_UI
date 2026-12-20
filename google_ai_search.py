"""Google 검색, 로컬 마스킹 및 Python 변경 검토."""
import io
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import tokenize
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from queue import Empty, Queue
from threading import Thread


sys.path.insert(0, str(Path(__file__).resolve().parent / "script"))
from engine.file_merge import finalize_changes
from engine.google_search import CodeMasker, fetch_google


def prepare_merge(source, path, start, end, replacement):
    old = source[start:end]
    proposal = finalize_changes(source, str(path), "", [(start, end, old, replacement)])
    if not proposal["diff"]:
        return source, proposal
    change, = proposal["changes"]
    return source[:start] + change["new"] + source[end:], proposal


class GoogleSearchApp:
    def __init__(self, root):
        self.root = root
        root.title("Google 검색과 Python 코드 병합")
        root.geometry("1050x800")
        self.masker = None
        self.target = None
        self.query = ""
        self.pending = None
        self.followup = tk.BooleanVar()
        self.attach = tk.BooleanVar()
        controls = ttk.Frame(root, padding=8)
        controls.pack(fill="x")
        for title, command in (
            ("Python 파일 열기", self.open_file), ("전송 미리보기", self.preview),
            ("Google 직접 검색", self.search), ("복원 및 diff", self.diff),
            ("수정안 병합하기", self.save),
        ):
            ttk.Button(controls, text=title, command=lambda fn=command: self.run(fn)).pack(side="left")
        ttk.Checkbutton(controls, text="연결 질문", variable=self.followup).pack(side="left")
        ttk.Checkbutton(controls, text="마스킹 코드 첨부", variable=self.attach).pack(side="left")
        self.question = self.box(root, "질문 · 검색 서비스로 전송할 문구를 입력하세요", 2)
        panes = ttk.Panedwindow(root, orient="horizontal")
        panes.pack(fill="both", expand=True)
        left, right = ttk.Frame(panes), ttk.Frame(panes)
        panes.add(left, weight=1)
        panes.add(right, weight=1)
        self.source = self.box(left, "원본 Python/JSON · 수정할 전체 줄을 선택하세요", 10)
        self.preview_box = self.box(right, "실제 전송 미리보기 · 사내 정보가 남았는지 확인하세요", 10)
        self.answer = self.box(root, "Google 검색 결과 · 병합할 교체 코드 검토", 6)
        self.result = self.box(root, "복원 결과 및 변경 내용", 8)
        self.status = tk.StringVar(value="질문을 입력하고 전송 미리보기를 누르세요.")
        ttk.Label(root, textvariable=self.status).pack(anchor="w", padx=8)

    @staticmethod
    def box(parent, title, height):
        ttk.Label(parent, text=title).pack(anchor="w", padx=8)
        widget = scrolledtext.ScrolledText(parent, height=height, undo=True, exportselection=False)
        widget.pack(fill="both", expand=True, padx=8, pady=3)
        return widget

    @staticmethod
    def put(widget, text):
        widget.delete("1.0", "end")
        widget.insert("1.0", text)

    def run(self, fn):
        try:
            fn()
        except (OSError, ValueError, SyntaxError, tokenize.TokenError, tk.TclError) as exc:
            messagebox.showerror("작업을 완료하지 못했습니다", str(exc))

    def open_file(self):
        name = filedialog.askopenfilename(filetypes=[("Python", "*.py")])
        if not name:
            return
        path = Path(name).resolve()
        raw = path.read_bytes()
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        text = raw.decode(encoding)
        crlf = "\r\n" in text
        if "\r" in text.replace("\r\n", "") or (crlf and "\n" in text.replace("\r\n", "")):
            raise ValueError("줄바꿈 형식이 섞인 파일은 병합할 수 없습니다.")
        self.target = path, raw, encoding, crlf
        self.pending = None
        self.put(self.source, text.replace("\r\n", "\n"))
        self.status.set(str(path))

    def preview(self):
        self.query = ""
        self.pending = None
        self.put(self.preview_box, "")
        masker = self.masker if self.followup.get() and self.masker else CodeMasker()
        selected = self.source.tag_ranges("sel")
        source = self.source.get(*selected) if selected else self.source.get("1.0", "end-1c")
        masked = masker.mask(source)
        question = masker.question(self.question.get("1.0", "end-1c").strip())
        query = "\n\n".join(part for part in (question, masked if self.attach.get() else "") if part)
        self.masker, self.query = masker, query
        self.put(self.preview_box, query)
        self.status.set("표시된 문구를 확인한 뒤 Google 검색을 여세요.")

    def search(self):
        if not self.query:
            raise ValueError("먼저 전송 미리보기를 만드세요.")
        if self.preview_box.get("1.0", "end-1c") != self.query:
            raise ValueError("미리보기가 바뀌었습니다. 다시 생성하세요.")
        if not messagebox.askyesno("Google 검색", "미리보기에 표시된 문구를 Google로 전송할까요?"):
            return
        self.pending = None
        query = self.query
        masker = self.masker
        results = Queue()
        self.status.set("Google 검색 결과를 가져오는 중…")

        def worker():
            try:
                results.put((fetch_google(query), None))
            except (ValueError, LookupError) as exc:
                results.put((None, str(exc)))

        def poll():
            try:
                found, error = results.get_nowait()
            except Empty:
                self.root.after(100, poll)
                return
            if self.query != query or self.masker is not masker:
                return
            if error:
                self.status.set(error)
                return
            self.put(self.result, masker.restore(found["overview"] or found["results"]))
            self.put(self.answer, "")
            self.status.set("Google 검색 결과 표시 완료")
            blocks = re.findall(r"(?ms)^\x60\x60\x60[ \t]*\n(.*?)^\x60\x60\x60[ \t]*$", found["overview"])
            if len(blocks) == 1:
                self.put(self.answer, blocks[0])

        Thread(target=worker, daemon=True).start()
        self.root.after(100, poll)

    def diff(self):
        self.pending = None
        answer = self.answer.get("1.0", "end-1c")
        if not answer.strip():
            raise ValueError("교체할 코드를 붙여넣으세요.")
        fenced = re.fullmatch(r"[ \t]*```(?:python|py)?[ \t]*\n(.*?)\n```\s*", answer, re.S | re.I)
        replacement = fenced[1] if fenced else answer
        replacement = (self.masker or CodeMasker()).restore(replacement)
        self.put(self.result, replacement)
        if not self.target:
            return
        path, raw, encoding, crlf = self.target
        original = raw.decode(encoding).replace("\r\n", "\n")
        if self.source.get("1.0", "end-1c") != original:
            raise ValueError("원본 창이 수정되었습니다. 파일을 다시 여세요.")
        selected = self.source.tag_ranges("sel")
        if not selected:
            raise ValueError("원본에서 교체할 줄을 선택하세요.")
        start, end = map(str, selected)
        start = self.source.index(start + " linestart")
        if not end.endswith(".0"):
            end = self.source.index(end + " lineend +1c")
        before = self.source.get("1.0", start)
        removed = self.source.get(start, end)
        after = self.source.get(end, "end-1c")
        replacement = replacement.rstrip("\n") + ("\n" if removed.endswith("\n") and (after or original.endswith("\n")) else "")
        start = len(before)
        candidate, proposal = prepare_merge(original, path, start, start + len(removed), replacement)
        delta = proposal["diff"]
        warnings = "\n".join(proposal["warnings"])
        self.put(self.result, ((warnings + "\n\n") if warnings else "") + (delta or "변경 사항이 없습니다."))
        if delta:
            self.pending = (candidate.replace("\n", "\r\n") if crlf else candidate).encode(encoding)

    def save(self):
        if self.pending is None:
            raise ValueError("먼저 복원 및 diff를 확인하세요.")
        path, raw, _, _ = self.target
        if not messagebox.askyesno("변경 저장", f"검토한 변경을 저장할까요?\n{path}"):
            return
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(self.pending)
        try:
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
            if path.read_bytes() != raw:
                raise ValueError("외부에서 파일이 변경됐습니다. 다시 열어 검토하세요.")
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        _, _, encoding, crlf = self.target
        self.target = path, self.pending, encoding, crlf
        self.put(self.source, self.pending.decode(encoding).replace("\r\n", "\n"))
        self.pending = None
        self.status.set("저장했습니다. PyCharm에서 변경 내용을 확인하세요.")


if __name__ == "__main__":
    window = tk.Tk()
    GoogleSearchApp(window)
    window.mainloop()
