"""Loopback-only local page for the PyNote HTML client."""
import argparse
import hashlib
import json
import os
import re
import threading
import time
import sqlite3
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _ThreadingHTTPServer
import socket
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from app import guide
from app.assistant import LocalAssistant
from app.crawl_review import Program
from app.edit_rules import LIMIT, diagnosis, suggest, syntax_error
from app.project import Catalogue
from app.plan import Plan, render, revise
from app.facts import answer_period
from app.generation import generate
from app.layout import explain_projects
from app.local_model import LocalModel
from app.minimal_edit import restore_endings
from engine.team import eligible
from app.source_parse import configure_source_warnings
from engine.web_tasks import parse_html, page_parts, route as web_task
from engine.journal import FOLLOW, Journal
from engine.feedback import repair, inline_feedback
from engine.preview import monthly_chat
from app.site_layout import prepare
from engine.model_profiles import annotate_download_html
from engine.studio import Studio
from engine.learning_domain import code_reference
from app.chrome_policy import valid_path, chrome_request, preference, example

HOME = Path(__file__).resolve().parent.parent
WEB = HOME / "web"
ASSETS = {"/": ("index.html", "text/html"), "/index.html": ("index.html", "text/html"),
          "/app.js": ("app.js", "text/javascript"), "/fetcher.js": ("fetcher.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"),
          "/icon.svg": ("icon.svg", "image/svg+xml"), "/config.js": ("config.js", "text/javascript")}


def unified(before, after):
    import difflib
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                                    fromfile="현재", tofile="수정안"))


def options(body):
    limit = body.get("max_bytes", LIMIT)
    if type(limit) is not int or not 1000 <= limit <= LIMIT:
        raise ValueError("파일 제한은 1 KB~2 MB 사이여야 합니다.")
    return dict(include_json=body.get("include_json") is True,
                include_csv=body.get("include_csv") is True, max_bytes=limit)


class Workspace:
    def __init__(self, root, state, output=None, local_url="", local_model="phi4-mini",
                 model_dir=None, web_dir=None):
        configure_source_warnings()
        self.root = Path(root).resolve()
        self.web_dir = Path(web_dir) if web_dir else WEB
        self.state_dir = None
        self.output = Path(output or self.root.parent / "craweld").absolute()
        managed_test = HOME / ".pynote" / "linux-test"
        inside_managed_test = (
            os.name != "nt"
            and managed_test.resolve() == managed_test
            and Path(state).resolve() == managed_test / "state"
            and self.output.resolve() == managed_test / "output"
        )
        if self.output.resolve().is_relative_to(self.root) and not inside_managed_test:
            raise ValueError("생성 폴더는 학습 폴더 밖에 지정하세요.")
        if self.root == Path(self.root.anchor):
            raise ValueError("서버 루트 전체를 지정할 수 없습니다.")
        key = hashlib.sha256(str(self.root).encode()).hexdigest()[:20]
        self.state_dir = Path(state)
        self.journal = Journal(self.state_dir, key)
        from engine.indexed_source import SourceIndex
        self.source_index = SourceIndex(self.state_dir / f"source-index-v1-{key}.db")
        self.catalogue = Catalogue(self.state_dir / f"project-{key}.db")
        if self.catalogue.root() not in (None, self.root):
            raise ValueError("프로젝트와 색인 경로가 다릅니다.")
        self.assistant = LocalAssistant(self.catalogue)
        from engine.project_guide import ProjectGuide
        self.project_guide = ProjectGuide(self.root)
        from engine.checklist_ocr import ChecklistOCR
        self.project_guide.ocr = ChecklistOCR(self.state_dir / key)
        from engine.project_knowledge import ProjectKnowledge
        self.project_knowledge = ProjectKnowledge(self.root, self.project_guide, self.state_dir / key)
        self.local = LocalModel(local_url, local_model)
        ollama = local_url == "http://127.0.0.1:11434/api/chat" and local_model == "phi4-mini"
        self.studio = Studio(state, model_dir, web_dir, key, self.catalogue, ollama=ollama)
        from engine.project_style import ProjectStyle
        self.studio.phi.project_style = ProjectStyle(self.catalogue, self.source_index, self.indexed_dependency, self.root)
        self.model_note = "대기" if local_url else "미설치"
        self.studio.model = self.model_note
        self.lock = threading.Lock()
        from app.ide_runtime import ScriptRunner
        self.runner = ScriptRunner(self.root)
        self.busy = False
        self.error = ""
        self.count = 0
        self.stats = self.catalogue.stats()
        self.knowledge_stats = {}
        self.learning_paused = self.project_knowledge.db.parent / "learning-paused"
        if self.learning_paused.exists():
            self.knowledge_stats = {"auto": "자동 학습 중지 · 학습하기로 재개"}
        self.learning_stop = threading.Event()
        self.learning_thread = None

    def status(self):
        from app.runtime import snapshot
        display = "예시 · examples/das" if self.root == WEB.parent / "examples/das" else str(self.root)
        health = snapshot(HOME, self.root, self.web_dir, self.state_dir or (HOME / ".state"))
        chosen = self.studio.active_model()
        return dict(app="pynote", root=display, stats=self.stats, busy=self.busy,
                    startup_warning=os.environ.get("PYNOTE_STARTUP_WARNING", ""),
                    error=self.error, progress=self.count, knowledge=self.knowledge_stats, topics=len(guide.TOPICS),
                    local_model=bool(self.local.url), local_name=self.local.model, health=health,
                    model=chosen, model_name=self.studio.phi.profiles[chosen]["name"],
                    model_installed=chosen in self.studio.phi.available())

    def diagnose(self):
        from app.runtime import repair_hint, snapshot
        data = snapshot(HOME, self.root, self.web_dir, self.state_dir or (HOME / ".state"))
        data["text"] = repair_hint(data)
        return data

    def browse(self, relative="", offset=0):
        from app.project import list_dir
        display = "예시 · examples/das" if self.root == HOME / "examples" / "das" else str(self.root)
        if not self.root.is_dir():
            return {"root": display, "path": "", "entries": [], "truncated": False}
        entries, truncated = list_dir(self.root, relative, offset=offset)
        return {"root": display, "path": str(relative or ""), "entries": entries,
                "truncated": truncated, "next_offset": offset + len(entries) if truncated else None}

    def open_folder(self, relative=""):
        """Open an existing project directory in Windows Explorer, never a file."""
        from app.project import linked, SKIP
        if not isinstance(relative, str) or len(relative) > 4096 or "\x00" in relative:
            raise ValueError("폴더 경로를 확인하세요.")
        relative = relative.replace("\\", "/")
        parts = relative.split("/") if relative else []
        if any(not part or part.startswith(".") or ":" in part or part.casefold() in SKIP for part in parts):
            raise ValueError("프로젝트 내부 폴더만 열 수 있습니다.")
        root = self.root.resolve(strict=True)
        folder = root
        for part in parts:
            folder = folder / part
            if linked(folder) or not folder.is_dir():
                raise ValueError("존재하는 일반 폴더만 열 수 있습니다.")
        if not folder.is_dir() or not folder.resolve(strict=True).is_relative_to(root):
            raise ValueError("프로젝트 내부 폴더만 열 수 있습니다.")
        if os.name != "nt":
            raise ValueError("Windows 탐색기 열기는 Windows에서만 지원합니다.")
        os.startfile(str(folder.resolve(strict=True)), "open")
        return {"opened": True}

    def view(self, name, *, full=False):
        from app.project import editor_preview
        return {"path": str(name or ""), **editor_preview(self.root.resolve(), name, search=full)}

    @staticmethod
    def normalized_source(data):
        return data["code"].replace("\r\n", "\n").replace("\r", "\n")

    def indexed_dependency(self, path):
        if not code_reference(path):
            return None
        try:
            data = self.view(path)
            if data.get("editable") and not data.get("clipped") and not data.get("note") and path.lower().endswith(".py"):
                return self.normalized_source(data)
        except (OSError, ValueError):
            pass
        return None

    def refresh_learned(self, revisions):
        try:
            if self.catalogue.refresh_learned(self.root, revisions):
                self.stats = self.catalogue.stats()
                self.assistant = LocalAssistant(self.catalogue)
            return True
        except (sqlite3.Error, OSError, ValueError):
            # The user's file may already be saved. Report the index separately.
            return False

    def sync_source_index(self, path=None, folder="", tracked=()):
        from app.project import editor_file, project_files
        if not self.root.is_dir() or self.root.resolve() != self.root:
            raise ValueError("프로젝트 경로를 확인하세요.")
        if not isinstance(folder, str) or not isinstance(tracked, (tuple, list)) or len(tracked) > 100:
            raise ValueError("동기화 범위를 확인하세요.")

        def missing(name):
            if not isinstance(name, str) or (path is not None and path != name):
                return False
            if folder and not name.startswith(folder + "/"):
                return False
            try:
                editor_file(self.root, name)
            except (FileNotFoundError, NotADirectoryError):
                return True
            except (OSError, ValueError):
                pass
            return False

        if path is not None:
            if not isinstance(path, str) or not path:
                raise ValueError("파일 경로를 확인하세요.")
            if not missing(path):
                data = self.view(path, full=True)
                if not data.get("editable") or data.get("clipped"):
                    raise ValueError("파일 전체를 색인할 수 없습니다.")
                if not path.lower().endswith(".py") or not code_reference(path):
                    return {"path": path, "code": data["code"], "revision": data["revision"], "text_only": True}
                entry, reused = self.source_index.sync(path, self.normalized_source(data), persist=True)
                return {"path": path, "code": data["code"], "revision": data["revision"],
                        "learning_synced": self.refresh_learned({path:data["revision"]}),
                        "reused": reused, "parsed": entry["parsed"],
                        "persistent": not self.source_index.storage_error}
        revisions = {}
        updated = reused_count = skipped = invalid = failures = 0
        if path is None:
            for name in project_files(self.root, folder, {".py"}):
                if not code_reference(name):
                    skipped += 1
                    continue
                try:
                    data = self.view(name, full=True)
                except (OSError, ValueError):
                    skipped += 1
                    continue
                if not data.get("editable") or data.get("clipped") or data.get("note"):
                    skipped += 1
                    continue
                revisions[name] = data["revision"]
                entry, reused = self.source_index.sync(name, self.normalized_source(data), persist=True)
                reused_count += int(reused)
                updated += int(not reused)
                invalid += int(not entry["parsed"])
                failures += int(self.source_index.storage_error)
        if not self.root.is_dir():
            raise ValueError("프로젝트 연결이 끊겨 삭제 반영을 보류했습니다.")
        deleted = self.source_index.prune_deleted(missing)
        stale = self.catalogue.prune_deleted(missing)
        if stale:
            self.stats = self.catalogue.stats()
            self.assistant = LocalAssistant(self.catalogue)
        deleted.update(stale)
        deleted.update(name for name in tracked if missing(name))
        if path is not None:
            deleted.add(path)
        return {"learning_synced": self.refresh_learned(revisions), "updated": updated, "reused": reused_count, "skipped": skipped,
                "removed": len(deleted), "deleted": sorted(deleted.intersection(
                    name for name in tracked if isinstance(name, str))),
                "missing": path is not None, "syntax_errors": invalid, "storage_errors": failures,
                "truncated": False, "persistent": not failures and not self.source_index.storage_error}

    def files(self):
        from app.project import list_python
        return {"paths": list_python(self.root)}

    def grep(self, query, offset=0):
        from app.project import search_page
        return search_page(self.root, query, offset)

    def save(self, name, code, revision=None):
        from app.project import write_file, editor_preview
        with self.lock:
            written = write_file(self.root.resolve(), str(name or ""), code, expected=revision)
            saved = editor_preview(self.root.resolve(), name, search=True)
            if not saved.get("editable") or self.normalized_source(saved) != code.replace("\r\n","\n").replace("\r","\n"):
                raise ValueError("저장 직후 파일이 다시 변경됐습니다. 편집본을 유지하고 디스크 원본을 확인하세요.")
            indexed = code_reference(name) and str(name).lower().endswith(".py") and saved.get("editable") and not saved.get("clipped")
            learning_synced = True
            if indexed:
                learning_synced = self.refresh_learned({str(name):saved["revision"]})
                try:
                    self.source_index.sync(str(name), self.normalized_source(saved), persist=True)
                except (sqlite3.Error, OSError, ValueError, RecursionError):
                    indexed = False
        return {"path": name, "bytes": written, "revision": saved["revision"],
                "learning_synced": learning_synced, "index_synced": bool(indexed and not self.source_index.storage_error)}

    def diff(self, name, code):
        from app.project import editor_preview
        preview = editor_preview(self.root.resolve(), name, search=True)
        if not preview["editable"]:
            raise ValueError("파일 전체를 편집할 수 없어 변경점을 만들지 않습니다.")
        before = preview["code"]
        return {"path": str(name or ""), "diff": unified(before, restore_endings(before, code or "")) or "변경점이 없습니다."}

    def start(self, settings, background=True, *, automatic=False, scan_only=False):
        with self.lock:
            if self.busy:
                raise ValueError("이미 학습 중입니다.")
            if automatic and self.learning_paused.exists():
                return
            if not automatic:
                self.learning_paused.unlink(missing_ok=True)
            self.busy, self.count, self.error = True, 0, ""

        def run():
            import time
            last_check = 0
            def cancelled():
                nonlocal last_check
                # Yield at file boundaries; never hold the inference gate for a scan.
                phi = self.studio.phi
                while phi.active or phi.workflow_active:
                    if self.learning_stop.wait(0.1):
                        return True
                if self.learning_stop.is_set():
                    return True
                now = time.monotonic()
                if now - last_check < 0.5:
                    return False
                last_check = now
                try:
                    import psutil
                    return psutil.virtual_memory().available <= 512 * 1024**2
                except ImportError:
                    # Explicit, dependency-free --scan-only still supports the code index.
                    return not scan_only
                except OSError:
                    return True
            try:
                if not self.root.is_dir() or self.root.resolve() != self.root:
                    raise ValueError("지정한 폴더를 확인하세요.")
                self.knowledge_stats = {"stage": "코드 색인"}
                self.catalogue.scan(self.root, progress=lambda n: setattr(self, "count", n),
                                    allow_empty=True, cancelled=cancelled, **settings)
                self.source_index.prune_deleted(
                    lambda name: not code_reference(name) or not (self.root / name).is_file()
                )
                self.stats = self.catalogue.stats()
                self.assistant = LocalAssistant(self.catalogue)
                self.knowledge_stats = {"stage": "CHECKLIST 이미지 학습"}
                ocr = self.project_guide.learn_checklist_images(cancelled)
                self.knowledge_stats = {"stage": "프로젝트 원본 학습", "ocr": ocr}
                learned = self.project_knowledge.learn_sources(cancelled)
                self.knowledge_stats = {"stage": "완료", "ocr": ocr, **learned}
            except InterruptedError:
                self.knowledge_stats = {**self.knowledge_stats, "stage": "중단"}
                self.error = "학습 중단 · 완료되지 않은 자료는 다음 학습에서 확인합니다."
            except (OSError, ValueError) as exc:
                self.error = f"학습 실패: {exc}"
            except Exception:
                self.error = "색인 갱신 실패 · 서버 권한과 디스크 공간을 확인하세요."
            finally:
                self.busy = False
        if background:
            threading.Thread(target=run, daemon=True).start()
        else:
            run()
        return self.status()

    def start_auto_learning(self):
        """One app-owned worker; no FAQ generation or model inference."""
        if self.learning_thread is not None:
            return
        from engine.auto_learning import AutoLearning
        worker = AutoLearning(self)
        self.learning_thread = threading.Thread(target=worker.run, daemon=True, name="pynote-learning")
        self.learning_thread.start()

    def stop_auto_learning(self):
        self.learning_stop.set()
        if self.learning_thread is not None:
            self.learning_thread.join(timeout=2)

    def handle(self, action, body):
        if action == "journal":
            items = self.journal.search(str(body.get("query", "")),
                agency=str(body.get("agency", "")), folder=str(body.get("folder", "")),
                status=str(body.get("status", "")), offset=body.get("offset", 0))
            return {"items": items, "folder": str(self.journal.path), "fts": self.journal.fts, "categories": self.journal.categories()}
        if action == "journal-detail":
            return self.journal.detail(body.get("id"))
        if action == "journal-update":
            return self.journal.update(body)
        if action not in {"ask", "edit", "engine-edit"}:
            return self._handle(action, body)
        if self.runner.status()["running"]:
            raise ValueError("다른 실행 작업이 진행 중입니다. 실행을 중지하거나 완료 후 질문하세요.")
        started = time.monotonic()
        if action=="ask" and body.get("editor_revision") is not None:
            focus = body.get("focus")
            if not isinstance(focus, str) or self.view(focus,full=True).get("revision") != body["editor_revision"]:
                raise ValueError("질문 파일의 디스크 원본이 변경됐습니다. 편집본을 확인하고 동기화하세요.")
        body = dict(body)
        body.pop("_past", None)
        body.pop("_skip_journal", None)
        # Resolve error intent before sample extraction can recast a response as parsing input.
        if (action == "ask" and body.get("source_scope") in (None, "", "none")
                and body.get("code_intent") != "edit"
                and not any(body.get(k) for k in ("focus", "code", "selection", "editor_base",
                                                  "console", "merge_request", "mentions", "journal_id"))):
            from engine.network_review import response_explanation
            explanation = response_explanation(body.get("question"), body.get("sample", ""))
            if explanation:
                return explanation
        if (action == "ask" and body.get("source_scope") in (None, "", "none")
                and body.get("code_intent") != "edit" and not body.get("merge_request")
                and not body.get("console") and not body.get("selection")):
            from app.chrome_policy import html_click_answer
            click = html_click_answer(body.get("question"), body.get("sample", ""), body.get("code", ""))
            if click:
                return click
        # A row-number request with a known file is a scoped editor request,
        # even when the client left the reference mode on "question only".
        if action == "ask" and body.get("chat_mode") == "ai" and not body.get("console"):
            from engine.indexed_source import question_lines
            requested = question_lines(body.get("question"))
            focus = body.get("focus")
            if requested and body.get("source_scope") in (None, "", "none", "indexed"):
                if isinstance(focus, str) and focus.lower().endswith(".py") and code_reference(focus):
                    body["source_scope"] = "indexed"
                    body.setdefault("cursor_line", requested[0])
                    if "code" not in body and "source_revision" not in body:
                        current = self.view(focus, full=True)
                        if current.get("clipped") or not current.get("editable"):
                            raise ValueError("전체 Python 파일을 먼저 열어 주세요.")
                        body["source_revision"] = current.get("revision")
        if (action == "ask" and body.get("source_scope") in (None, "", "none")
                and body.get("code_intent") != "edit"
                and not any(body.get(k) for k in ("focus","code","selection","editor_base","console",
                                                 "manual_model","merge_request","mentions","journal_id"))):
            from engine.instant import answer
            direct = answer(body.get("question"), body.get("sample", ""))
            if direct:
                return direct
        # Guide lookups must never consume an editor request or its selection.
        if (action == "ask" and body.get("source_scope") in (None, "", "none")
                and body.get("code_intent") != "edit"
                and not any(body.get(k) for k in ("focus", "code", "selection", "editor_base", "console",
                                                 "sample", "manual_model", "merge_request", "mentions", "journal_id"))):
            query = str(body.get("question") or "")
            from app.common_patterns import answer as common_answer
            recipes = common_answer(self.catalogue.db, query)
            if recipes is not None:
                return recipes
            if body.get("chat_mode") != "ai" and re.search(r"기간|시작일|종료일|(?:프로젝트|폴더)\s*구조", query):
                stats = self.catalogue.stats()
                answer = answer_period(stats, query) or explain_projects(stats, query)
                if answer:
                    return {"text": answer, "focus": None, "hits": []}
            guide_answer = self.project_knowledge.answer(query)
            if guide_answer is None:
                guide_answer = self.project_guide.answer(str(body.get("question") or ""))
            if guide_answer is not None:
                return guide_answer
        selected = str(body.get("journal_id") or "")
        if selected or action == "engine-edit" or (body.get("chat_mode") != "ai" and (body.get("auto_roles") or body.get("local_model"))):
            try:
                hits = self.journal.recall(body)
            except (OSError, sqlite3.Error):
                hits = []
            if selected and not hits:
                raise ValueError("선택한 기록이 없습니다. 다시 선택하세요.")
            if hits:
                body["_past"] = hits[0]
                if selected and not body.get("focus"):
                    body.setdefault("agency", hits[0]["agency"])
                    body.setdefault("folder", hits[0]["folder"])
        try:
            result = None
            # A one-shot model choice must not require installed weights for local extraction.
            if (action == "ask" and body.get("manual_model") and not body.get("console")
                    and body.get("source_scope") in (None, "", "none")
                    and not body.get("mentions") and not body.get("merge_request")
                    and body.get("code_intent") != "edit"):
                sample = body.get("sample", "")
                question = str(body.get("question") or "")
                if isinstance(sample, str) and "\x00" not in sample and "\x00" not in question:
                    result = parse_html(*page_parts(question, sample))
                    if result:
                        from engine.journal import safe
                        body["_skip_journal"] = not safe(sample) or not safe(question)
            if result is None and body.get("manual_model") and action in {"ask","engine-edit"}:
                row=self.studio.models.gemma(body["manual_model"])
                body["auto_roles"]=True
                with self.studio.phi.manual(row):
                    result=self._handle(action,body)
            elif result is None:
                result = self._handle(action, body)
        except (SyntaxError, ValueError, OSError) as exc:
            try:
                self.journal.save(body, {"text": type(exc).__name__+" · "+str(exc)[:300]}, failed=True)
            except (OSError, sqlite3.Error, ValueError, TypeError):
                pass
            raise
        try:
            ident = self.journal.save(body, result)
            status = "로컬 DB 기록 저장" if ident else "인증값·개인정보 가능성으로 로컬 기록 제외"
        except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError):
            ident, status = "", "대화 기록 저장 실패"
        style_note = next((item for item in result.get("trace", []) if item.startswith("학습 관례 · ")), "")
        if style_note.startswith("학습 관례 · 코드 샘플") and result.get("merge_changes"):
            result["merge_auto_allowed"] = False
            style_note += " · 샘플 수정안 직접 검토 필요"
        if style_note:
            result["source_status"] = " · ".join(filter(None, (result.get("source_status"), style_note)))
        if result.get("answer_mode") == "ai":
            result["metrics"] = {**(result.get("metrics") or {}), "total_seconds": round(time.monotonic()-started, 3)}
        return {**result, "journal_status": status, "record_id": ident}

    def _handle(self, action, body):
        if action == "status":
            data = self.status()
            from engine.diagnostic_rules import RULES
            data["diagnostic_names"] = [name for name in RULES if not name.endswith(("Error", "Exception", "Warning"))]
            data["engine"] = self.studio.status()
            warning = data["engine"].get("catalog_warning")
            if warning:
                data["startup_warning"] = (warning + " " + data["startup_warning"]).strip()
            return data
        if action == "nocode-html":
            from engine.nocode_html import build
            from soupsieve import SelectorSyntaxError
            try:
                return build(body.get("html", ""), body.get("selector", ""), body.get("mode", "auto"), body.get("fields"), body.get("columns"), body.get("join") or "", body.get("on") or "")
            except SelectorSyntaxError as exc:
                raise ValueError("CSS 선택자 문법을 확인하세요.") from exc
        if action == "nocode-json":
            from engine.nocode_json import build as build_json
            return build_json(body.get("html") or body.get("text") or "", body.get("selector", ""), body.get("columns"), body.get("join") or "", body.get("on") or "")
        # The system check sends no log. An explicitly empty log still belongs to log analysis.
        if action == "diagnose" and "log" not in body and not body.get("explicit"):
            return self.diagnose()
        if action in {"diagnose", "diagnosis-confirm"}:
            from engine.diagnostics import diagnose, history, RULES, DATABASE
            db = self.journal.path.with_name(self.journal.path.stem + "-diagnosis.sqlite3")
            if action == "diagnose":
                return diagnose(self.root, db, body)
            key = str(body.get("signature", ""))
            if key not in RULES and key not in DATABASE and not re.fullmatch(r"HTTP [45][0-9]{2}", key):
                raise ValueError("등록되지 않은 진단 유형입니다.")
            return {"cases": history(db, key, body.get("action", 0))}
        if action in {"google-preview", "google-answer", "google-status"}:
            from engine.google_search import handle
            return handle(action, body)
        if action == "nocode-fetcher":
            from engine.fetcher_plan import plan as plan_fetcher
            if body.get("phase") in {"remember", "recall"}:
                from engine.fetcher_assist import preference as fetcher_preference
                return fetcher_preference(self.root, self.state_dir, body)
            if body.get("phase") in {"open", "query", "discover", "inspect_query"} and not (
                body.get("phase") == "open" and str(body.get("html") or "").strip()
            ):
                if os.environ.get("PYNOTE_FETCHER_ONLINE", "1") != "1":
                    raise ValueError("공개 화면 조회가 꺼져 있습니다. PYNOTE_FETCHER_ONLINE=0 설정을 해제하고 다시 시작하세요.")
                import subprocess
                import sys
                timeout = 120 if body.get("phase") in {"discover", "inspect_query"} else 100
                if (body.get("quick_menu") is True and body["phase"] in {"open", "query"}
                        and str(body.get("method") or "GET").upper() == "GET"):
                    timeout = 8
                try:
                    process = subprocess.run(
                        [sys.executable, "-X", "utf8", "-m", "engine.fetcher_online"],
                        cwd=HOME / "script", input=json.dumps(body), encoding="utf-8",
                        capture_output=True, timeout=timeout, check=True,
                    )
                    result = json.loads(process.stdout)
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    raise ValueError("공개 화면 조회에 실패했거나 제한 시간을 초과했습니다.") from exc
                if result.get("error"):
                    raise ValueError(result["error"])
                return result
            return plan_fetcher(body)
        if action == "nocode-build":
            from engine.nocode_codegen import build as build_job
            return build_job(body, db_path=str(self.catalogue.db), root=self.root)
        if action == "nocode-similar":
            from engine.nocode_codegen import recommend
            return recommend(body, db_path=str(self.catalogue.db), root=self.root)
        if action == "nocode-merge":
            from engine.nocode_codegen import merge_sources
            return merge_sources(body.get("base", ""), body.get("generated", ""), body.get("selection"), str(body.get("path") or ""))
        if action == "common-function-source":
            from app.body_samples import enclosing_function
            from engine.journal import safe
            path, line = body.get("path"), body.get("line")
            if not isinstance(path, str) or type(line) is not int or line < 1:
                raise ValueError("학습 파일과 행 번호를 확인하세요.")
            data = self.view(path, full=True) if code_reference(path) and path.lower().endswith(".py") else {}
            if not data.get("editable") or data.get("clipped") or data.get("note"):
                raise ValueError("원본 Python 파일을 읽을 수 없습니다.")
            try:
                sample = enclosing_function(data["code"], line)
            except (SyntaxError, ValueError, RecursionError) as exc:
                raise ValueError("현재 Python 파일의 함수 구조를 읽을 수 없습니다.") from exc
            if not sample:
                raise ValueError("해당 행에서 함수를 찾지 못했습니다. 파일이 바뀌었다면 다시 학습하세요.")
            if len(sample["code"]) > 160000 or not safe(sample["code"]):
                return {"name": sample["name"], "start": sample["start"], "end": sample["end"],
                        "notice": "민감한 값이 의심되거나 함수가 너무 깁니다. 표시된 위치에서 원본을 확인하세요."}
            return sample
        if action == "common-recipes":
            from app.common_patterns import catalogue, library
            role = body.get("role", "PY")
            items = catalogue(self.catalogue.db, role)
            if body.get("new_project") is not True:
                return {"items": [{k:v for k,v in item.items() if k not in ("definition","example")} for item in items]}
            other = catalogue(self.catalogue.db, "VALID" if role == "PY" else "PY")
            return {"items": items, "module": library(items + other) if items or other else ""}
        if action == "browse":
            return self.browse(str(body.get("path") or ""), body.get("offset", 0))
        if action == "open-folder":
            return self.open_folder(body.get("path", ""))
        if action == "source-index-sync":
            with self.lock:
                if self.busy:
                    raise ValueError("기존 프로젝트 학습이 끝난 후 동기화하세요.")
                if body.get("project") is True:
                    return self.sync_source_index(folder=body.get("folder", ""), tracked=body.get("tracked", []))
                return self.sync_source_index(body.get("path", ""), tracked=body.get("tracked", []))
        if action == "syntax-check":
            from app.syntax_diagnostics import diagnostics
            code = body.get("code")
            result = diagnostics(code, body.get("path"), names=body.get("names") is True)
            if body.get("dependencies") is True and str(body.get("path", "")).lower().endswith(".py") and not any(e.get("kind") != "unresolved" for e in result["errors"]):
                from app.ide_runtime import environment_report, import_diagnostics, interpreter
                from app.project import editor_file
                try:
                    editor_file(self.root, body["path"])
                except FileNotFoundError:
                    result["dependencies_checked"] = False
                    result["dependency_note"] = "파일이 디스크에 없어 편집 중인 코드만 검사했습니다."
                else:
                    chosen = self.runner.chosen()
                    result["errors"].extend(import_diagnostics(code, self.root, body["path"], executable=chosen))
                    result["interpreter"] = chosen
                    result["environment"] = environment_report(chosen)
                    result["dependencies_checked"] = chosen == interpreter()
                    if not result["dependencies_checked"]:
                        result["dependency_note"] = "선택 환경은 실행하지 않고 패키지 메타데이터만 확인합니다. import 성공 여부는 미검증입니다."
            baseline = body.get("baseline")
            if baseline is not None:
                if not isinstance(baseline, str) or len(baseline.encode("utf-8")) > LIMIT:
                    raise ValueError("변경점 기준 원문이 너무 큽니다.")
                result["diff"] = unified(baseline, code) if baseline != code else ""
            return result
        if action == "project-syntax":
            from app.syntax_diagnostics import project_syntax
            return project_syntax(self.root)
        if action == "interpreters":
            from app.ide_runtime import interpreter_choices
            return {"items": interpreter_choices(self.root), "selected": self.runner.chosen()}
        if action == "interpreter-select":
            path = self.runner.use(body.get("path") or "")
            from app.ide_runtime import environment_report
            return {"selected": path, "environment": environment_report(path)}
        if action == "run-status":
            return self.runner.status()
        if action == "run-stop":
            return self.runner.stop()
        if action == "run-python":
            if body.get("confirmed") is not True:
                raise ValueError("실행 확인이 필요합니다.")
            path = body.get("path")
            data = self.view(path, full=True)
            if not data.get("editable") or data.get("clipped") or data.get("revision") != body.get("revision"):
                raise ValueError("실행할 파일을 먼저 저장하고 최신 원본을 확인하세요.")
            from app.edit_rules import syntax_error
            error = syntax_error(data["code"])
            if error:
                raise error
            from app.ide_runtime import run_guard
            run_guard(self.runner, path, body.get("confirmed"), False)
            phi = self.studio.phi
            if not phi.gate.acquire(False):
                raise ValueError("AI 작업이 진행 중입니다. 완료 후 실행하세요.")
            try:
                phi.close(switching=True)
                return self.runner.start(path)
            finally:
                phi.gate.release()
        if action == "view":
            if body.get("search") is True:
                from app.project import editor_preview, PREVIEW
                data = editor_preview(self.root, body["path"], search=True)
                if body["path"].lower().endswith(".py") and data["bytes"] > PREVIEW:
                    data["editable"] = False
                return data
            return self.view(body.get("path"), full=body.get("full") is True)
        if action == "files":
            return self.files()
        if action == "grep":
            return self.grep(body.get("query"), body.get("offset", 0))
        if action == "save":
            return self.save(body.get("path"), body.get("code"),body.get("revision"))
        if action == "diff":
            return self.diff(body.get("path"), body.get("code") if isinstance(body.get("code"), str) else "")
        if action=="ask" and body.get("console"):
            from engine.network_review import check_only, diagnosis as network_diagnosis, review
            log = body["console"]
            task = body.get("question", "")
            if (isinstance(log, str) and isinstance(task, str) and task.strip() and check_only(task)
                    and body.get("chat_style", "fast") == "fast" and not body.get("clipped")
                    and str(body.get("focus") or "").lower().endswith(".py")
                    and isinstance(body.get("code"), str) and 0 < len(body["code"].encode()) <= LIMIT
                    and network_diagnosis(log)):
                return {"text":"로컬 빠른 점검\n\n" + review(log, body["code"]), "local":True, "network_review":True}
            return repair(self.studio,body)
        if action=="ask" and body.get("chat_mode") != "ai" and not body.get("sample") and body.get("focus") and body.get("code") and body.get("auto_roles") is True:
            parsed=inline_feedback(body.get("question",""))
            if parsed:
                return repair(self.studio,{**body,**parsed})
        if action.startswith("engine-"):
            return self.studio.dispatch(action, body)
        if action == "knowledge-questions":
            return {"questions": [], "deferred": True}
        if action == "checklist-learn":
            with self.lock:
                if self.busy:
                    raise ValueError("학습 중입니다.")
                return {"ocr": self.project_guide.learn_checklist_images()}
        if action == "scan":
            return self.start(options(body))
        if action == "forget":
            with self.lock:
                if self.busy:
                    raise ValueError("학습이 끝난 후 삭제하세요.")
                self.learning_paused.touch()
                self.catalogue.forget()
                self.source_index.clear()
                self.project_knowledge.clear()
                self.project_guide.ocr.clear()
                (self.project_knowledge.db.parent / "auto-learning.json").unlink(missing_ok=True)
                self.knowledge_stats = {"auto": "자동 학습 중지 · 학습하기로 재개"}
                self.studio.phi.project_style.cache.clear()
                self.stats = self.catalogue.stats()
                self.assistant = LocalAssistant(self.catalogue)
                self.error = ""
                return self.status()
        # Readers use the last committed index while a new scan is in progress.
        question = str(body.get("question", ""))
        question.encode("utf-8")
        code = body.get("code", "")
        if "\x00" in question or (isinstance(code, str) and "\x00" in code):
            raise ValueError("입력에 잘못된 문자가 있습니다.")
        if not isinstance(code, str) or len(code.encode()) > LIMIT:
            raise ValueError("별도 코드 파일은 2 MB 이하로 입력하세요.")
        if action == "ask" and body.get("chat_mode") == "ai":
            from engine.sample_fragment import split_sample, guidance
            raw_sample = body.get("sample", "")
            if not isinstance(raw_sample, str) or "\x00" in raw_sample or len(raw_sample.encode()) > LIMIT:
                raise ValueError("첨부 표본은 2 MB 이하의 텍스트여야 합니다.")
            task, fragment, kind, partial = split_sample(question, raw_sample)
            if kind == "HTML/XML" and not raw_sample:
                # Retain existing HTML task extraction, including inline suffix requests.
                html_task, html_page = page_parts(question, "")
                if html_page:
                    task, fragment = html_task, html_page
            if kind and fragment:
                body = {**body, "sample": fragment}
                question = task
                if kind == "JSON":
                    if partial and not self.studio.phi.available() and not body.get("focus") and not body.get("mentions"):
                        from engine.sample_fragment import observed_keys
                        from engine.journal import safe as safe_key
                        keys = [key for key in observed_keys(fragment) if safe_key(key)]
                        return {"text": "JSON 발췌 표본 · 관찰된 키 후보: " + ", ".join(keys) + "\n전체 응답과 배열 경로는 미확인입니다. 상세 분석에는 로컬 모델이 필요합니다.", "local": True}
                    if partial:
                        question += "\n" + guidance(kind, partial)
                elif kind == "HTML/XML":
                    # Preserve fast deterministic extraction for HTML fragments.
                    if body.get("source_scope") in (None, "", "none") and not body.get("focus") and not body.get("mentions") and body.get("code_intent") != "edit":
                        parsed = parse_html(task, fragment)
                        if parsed:
                            parsed["text"] += " · 제공된 표본 범위 기준 (전체 페이지 미확인)"
                            return parsed
                    question += "\n" + guidance(kind, partial)
            from engine.journal import safe
            from engine.long_input import cost
            history = body.get("conversation", [])
            if not isinstance(history, list) or len(history) > 8:
                raise ValueError("대화 맥락 형식을 확인하세요.")
            recent = []
            for item in history:
                if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                    raise ValueError("대화 맥락 형식을 확인하세요.")
                text = item.get("content")
                if not isinstance(text, str) or len(text) > 2500:
                    raise ValueError("대화 맥락 길이를 확인하세요.")
                recent.append({"role": item["role"], "content": text})
            while recent and cost(recent) > 6000:
                recent.pop(0)
            sample = body.get("sample", "")
            if not isinstance(sample, str) or "\x00" in sample or len(sample.encode()) > LIMIT:
                raise ValueError("첨부 표본은 2 MB 이하의 텍스트여야 합니다.")
            scope = body.get("source_scope", "")
            if scope not in {"", "none", "selection", "file", "indexed"}:
                raise ValueError("참고 코드 범위를 확인하세요.")
            focus = body.get("focus", "")
            if not isinstance(focus, str) or len(focus) > 1000:
                raise ValueError("참고 파일 경로를 확인하세요.")
            indexed_status = None
            indexed_bounds = None
            indexed_refs = []
            if scope == "indexed":
                if not focus or not focus.lower().endswith(".py") or not code_reference(focus):
                    raise ValueError("빠른 코드 검색은 전체 Python 파일을 열어 사용하세요.")
                current = self.view(focus, full=True)
                if current.get("clipped") or not current.get("editable"):
                    raise ValueError("전체 파일을 편집할 수 없습니다.")
                saved_source = self.normalized_source(current)
                revision = body.get("source_revision")
                if revision is not None:
                    if not isinstance(revision, str) or revision != current.get("revision"):
                        self.source_index.sync(focus, saved_source, persist=True)
                        raise ValueError("디스크 원본이 변경되었습니다. 현재 파일 동기화 후 행 번호를 확인하고 질문하세요.")
                    if "code" not in body:
                        code = saved_source
                if code != saved_source:
                    # Persist the actual disk revision; keep a separate draft entry.
                    self.source_index.sync(focus, saved_source, persist=True)
                if not code.strip():
                    raise ValueError("검색할 Python 원문이 없습니다.")
                indexed_bounds, indexed_refs, indexed_status = self.source_index.retrieve(
                    focus, code, question, body.get("cursor_line") or 1, self.studio.phi.context,
                    persist=code == saved_source, load=self.indexed_dependency)
                if code != saved_source:
                    indexed_status += " · 미저장 편집본 (메모리 색인)"
                if body.get("chat_style", "fast") == "fast":
                    if not re.search(r"아까|이전|앞서|방금|위\s*답변|이어서|그대로|다시|추가로|그\s*부분|그렇게|그걸", question):
                        recent = []
                    else:
                        recent = recent[-2:]
                        while recent and cost(recent) > 1200:
                            recent.pop(0)
                full_source = code
                lo, hi = indexed_bounds
                code = full_source[lo:hi]
                start = full_source.count("\n", 0, lo) + 1
                end = full_source.count("\n", 0, hi - 1) + 1
                # Keep the original request object so journal privacy flags propagate.
                body.update(editor_base=full_source, code=code, selection={
                    "start": start, "end": end, "from": len(full_source[:lo].encode("utf-16-le")) // 2,
                    "to": len(full_source[:hi].encode("utf-16-le")) // 2})
                scope = "selection"
            attached_body = body
            label = focus
            if scope == "selection":
                selection = body.get("selection")
                if not focus or not code.strip() or not isinstance(selection, dict):
                    raise ValueError("선택할 코드와 행 범위를 확인하세요.")
                start, end = selection.get("start"), selection.get("end")
                if type(start) is not int or type(end) is not int or not 1 <= start <= end:
                    raise ValueError("선택한 코드 행 범위를 확인하세요.")
                label = f"{focus} ({start}–{end}행 선택)"
                attached_body = {**body, "focus": "", "code": ""}
            elif scope == "file" and (not focus or not code.strip()):
                raise ValueError("참고할 전체 파일을 먼저 열어 주세요.")
            if scope in ("file", "selection"):
                # Current editor buffer is the authoritative source; same-file
                # mentions must not replace it with disk content or widen a selection.
                attached_body = {**attached_body, "mentions": [p for p in (body.get("mentions") or []) if p != focus]}
            attached = self.attachments(attached_body)
            other = "\n\n".join(item["path"] + ("\n(앞부분만)\n" if item["clipped"] else "\n") + item["code"] for item in attached)
            if scope in ("file", "selection"):
                source = code
            else:
                source = other
                if code and not any(item["path"] == focus for item in attached):
                    source = "\n\n".join(part for part in (source, label + "\n" + code if label else code) if part)
            # Local inference may inspect auth-related text. Do not persist a
            # conversation that the existing conservative storage filter flags.
            editor_base = body.get("editor_base", "")
            if not isinstance(editor_base, str) or "\x00" in editor_base or len(editor_base.encode()) > LIMIT:
                raise ValueError("병합 원본은 2 MB 이하의 텍스트여야 합니다.")
            if not all(safe(value) for value in (question, source, other, sample, editor_base, *(item["content"] for item in recent), *(item["code"] for item in indexed_refs))):
                body["_skip_journal"] = True
            style = body.get("chat_style", "fast")
            model = body.get("chat_model", "")
            request_id = body.get("request_id", "")
            if not isinstance(request_id, str) or len(request_id) > 80:
                raise ValueError("AI 요청 ID를 확인하세요.")
            from engine.file_merge import should_prepare_patch, wants_edit, wants_merge
            from engine.code_context import selection_bounds, selection_context
            intent = body.get("code_intent", "auto")
            if intent not in ("auto", "explain", "edit"):
                raise ValueError("코드 처리 방식을 확인하세요.")
            from engine.network_review import MARKER, check_only, diagnosis as network_diagnosis, review
            task = question.split(MARKER, 1)[0]
            scoped_python = scope in ("selection", "file") and focus.lower().endswith(".py")
            network = scoped_python and network_diagnosis(question)
            bounds = None
            if scope == "selection" and editor_base:
                bounds = selection_bounds(editor_base, code, selection)
            if (network and intent != "edit" and check_only(question) and not attached
                    and not sample and not body.get("manual_model") and style == "fast"):
                return {"text": "로컬 빠른 점검 · " + label + "\n\n" + review(question, editor_base or code, bounds),
                        "network_review": True, "local": True, "focus": focus}
            surroundings = []
            if scope == "selection" and editor_base:
                surroundings = indexed_refs if indexed_status else selection_context(editor_base, bounds, min(1800, self.studio.phi.context // 2))
                if body.get("auto_related", True) is True and focus.lower().endswith(".py"):
                    from engine.related_data import related_data
                    first = editor_base.count("\n", 0, bounds[0]) + 1
                    last = editor_base.count("\n", 0, bounds[1]-1) + 1
                    budget = min(2600, self.studio.phi.context // 2)
                    related = related_data(self.root, focus, editor_base, first, last, question, budget)
                    if not indexed_status:
                        entry, _ = self.source_index.sync(focus, editor_base, persist=False)
                        related.extend(self.source_index.dependency_refs(
                            focus, editor_base, entry, code, first, last, self.indexed_dependency,
                            budget-cost(related)))
                    explicit = {item["path"] for item in attached}
                    surroundings.extend(item for item in related
                                        if item["path"] not in explicit and code_reference(item["path"]) and safe(item["code"]))
            edit_requested = should_prepare_patch(task, intent, body.get("merge_request") is True)
            if network and intent == "auto" and check_only(question):
                edit_requested = False
            if (intent != "edit" and not body.get("merge_request") and not attached
                    and not indexed_status and not body.get("console")):
                markup = sample
                if scope in ("selection", "file") and not sample and focus.lower().endswith((".html", ".htm", ".txt")):
                    markup = code
                if markup or (not code and "<" in question):
                    parsed = parse_html(*page_parts(question, markup))
                    if parsed:
                        return parsed
            if body.get("auto_related", True) is True:
                project_context = self.project_knowledge.context(question, focus, min(1600, self.studio.phi.context // 2), include_guide=False)
                if project_context and safe(project_context):
                    surroundings = [*surroundings, {"path": "DAS 프로젝트 학습 근거", "code": project_context}]
            if (scope in ("file","selection") and body.get("auto_related",True) is True
                    and not body.get("_skip_journal") and not body.get("journal_id")):
                try:
                    note = self.journal.confirmed_note(focus, str(body.get("console") or question))
                except sqlite3.Error:
                    note = ""
                if note:
                    surroundings.append({"path":"동일 파일·오류의 성공 메모 (참고용)", "code":note})
            if scope in ("file", "selection") and edit_requested:
                # Use the exact submitted editor buffer, including unsaved changes.
                # Other attachments are context only, never merge targets.
                if not focus or not code.strip():
                    raise ValueError("수정할 전체 파일을 먼저 열어 주세요.")
                current = self.view(focus, full=True)
                if current.get("clipped") or current.get("editable") is False or current.get("note"):
                    raise ValueError("전체 원문을 편집할 수 없는 파일입니다. 자동 병합하지 않았습니다.")
                references = [{"path": item["path"], "code": item["code"]} for item in attached if item["path"] != focus]
                base = code
                if scope == "selection":
                    if bounds is None:
                        raise ValueError("선택 코드 병합 위치를 다시 지정하세요.")
                    base = editor_base
                result = self.studio.file_edit(question, base, focus, style=style, model=model,
                                             request_id=request_id, references=references, sample=sample,
                                             selection=bounds, history=recent, surrounding=surroundings)
                if network:
                    result["text"] = review(question, base, bounds, editing=True) + "\n\n수정안 검토\n" + result["text"]
                    result["network_review"] = True
                # Ambiguous requests require review even when auto-merge is on.
                if indexed_status:
                    result["source_status"] = indexed_status + " · " + result.get("source_status", "")
                    result["indexed_selection"] = {k: body["selection"][k] for k in ("from", "to")}
                return {**result, "merge_auto_allowed": not result.get("merge_warnings") and not indexed_status and not result.get("chunk_count") and (intent == "edit" or wants_edit(task))}
            if scope in ("selection", "file") and other:
                sample = "\n\n".join(part for part in (sample, "추가 참고 파일 (현재 원문과 별도)\n" + other) if part)
            result = self.studio.chat(question, source, past=body.get("_past"), history=recent,
                                    sample=sample, style=style, model=model, request_id=request_id,
                                    source_scope=scope, source_label=label, surrounding=surroundings)
            if indexed_status:
                result["source_status"] = indexed_status + " · " + result.get("source_status", "")
            return result
        if action == "ask" and question:
            paths = body.get("mentions") or [body.get("focus")]
            in_valid = isinstance(paths, list) and any(valid_path(p) for p in paths if isinstance(p, str))
            if in_valid and not chrome_request(question) and re.search("입수|수집|크롤|c30|가이드|공통|코드.*(?:작성|생성|만들)", question, re.I) and not re.search("기간|설명|분석|함수찾기", question):
                question = "VALID " + question
        if action=="ask" and (body.get("sample") or not body.get("mentions")):
            result=web_task(self.studio,body)
            if result is not None:
                return result
        past = body.get("_past")
        if action == "ask" and question and past and (body.get("journal_id") or FOLLOW.search(question)) and not body.get("mentions"):
            if self.studio.phi.available():
                return self.studio.answer(question, code, past=past)
            if body.get("journal_id"):
                raise ValueError("선택한 기록을 이어서 사용하려면 로컬 모델이 필요합니다.")
        if action == "ask" and question and not body.get("mentions") and (body.get("local_model") is True or body.get("auto_roles") is True):
            monthly = monthly_chat(question)
            if monthly:
                return monthly
        if action == "ask" and question and body.get("local_model") is True:
            phi=self.studio.phi
            if phi.ollama or (not self.local.url and phi.available()):
                return self.studio.answer(question,code, **({"past":past} if past else {}))
            return self.local.answer(question)
        if action == "ask" and question:
            if (body.get("auto_roles") is True and not body.get("mentions")
                    and len(question.encode()) > self.studio.phi.context//2 and self.studio.phi.available()):
                return self.studio.answer(question,code, **({"past":past} if past else {}))
            if body.get("manual_model") and not body.get("mentions"):
                return self.studio.answer(question,code,past=past)
            draft = body.get("draft") or {}
            config = body.get("config") or ""
            generated = generate(question, draft, config, self.output, self.catalogue.stats().get("projects"))
            if generated:
                return generated
            if (body.get("auto_roles") is True and self.studio.phi.available()
                    and eligible(question) and not body.get("mentions")
                    and not re.search(r"\bsql\b|삭제 SQL",question,re.I)):
                return self.studio.answer(question,code, **({"past":past} if past else {}))
        if action == "plan":
            history = body.get("history", [])
            if not isinstance(history, list) or not 1 <= len(history) <= 50:
                raise ValueError("1~50개 요청을 입력하세요.")
            plan, selected = Plan(), 0
            for number, request in enumerate(history, 1):
                try:
                    if not isinstance(request, str) or not request.strip():
                        raise ValueError("비어 있지 않은 문장으로 요청하세요.")
                    request.encode("utf-8")
                    plan, selected = revise(plan, request, selected)
                except ValueError as exc:
                    raise ValueError(f"{number}번째 요청: {exc}") from exc
            source = render(plan, "", None)
            return {"steps": [s.title() for s in plan.steps], "selected": selected, "code": source,
                    "common": plan.common, "timeout": plan.timeout, "retry": plan.retry, "headless": plan.headless}
        if action == "open":
            # Only a project-indexed Python file may be opened, never an arbitrary path.
            hit = self.catalogue.python_file(body.get("path"))
            return {"code": self.catalogue.source(hit)}
        if action == "search":
            hits = self.catalogue.search(question, str(body.get("mode", "")), limit=100)
            return {"hits": [asdict(h) for h in hits]}
        if action == "review":
            return {"text": diagnosis(code) if syntax_error(code) else Program(code).summary()}
        if action == "comments":
            import io
            import tokenize

            notes = []
            try:
                for token in tokenize.generate_tokens(io.StringIO(code).readline):
                    if token.type == tokenize.COMMENT:
                        notes.append(
                            {"line": token.start[0], "text": token.string[:240]}
                        )
            except (tokenize.TokenError, IndentationError, SyntaxError):
                return {"notes": notes, "partial": True}
            return {"notes":notes,"partial":False}
        if action == "complete":
            prefix = str(body.get("prefix", ""))[:120]
            return {"choices": [asdict(c) for c in self.assistant.complete(prefix, code, 8)]}
        # Conversation state is private to the requesting browser tab.
        from copy import copy
        assistant = copy(self.assistant)
        focus = body.get("focus")
        if isinstance(focus, str) and len(focus) <= 1000 and any(assistant.evidence(focus)):
            assistant.focus = focus
        if action == "edit":
            reason = "수정안을 확인한 후 적용하세요."
            if re.search("오타|기존.*타임아웃|프로젝트.*타임아웃", question):
                updated, reason = assistant.adapt(code, question)
            elif re.search("추가|삽입|완성", question) and not re.search("상태|인덱스|콜론|괄호", question):
                updated, reason = assistant.insert(code, question, int(body.get("line", 1)))
            else:
                updated = suggest(code, question)
            return {"code": updated, "text": reason + "\n" + diagnosis(updated), "focus": assistant.focus}
        if action == "ask" and question:
            attached = self.attachments(body)
            from app.error_lab import analyze_question, try_quick_fix
            lab = analyze_question(question, code if isinstance(code, str) else "", self.root)
            if lab:
                result = self.with_attachment(attached, question, assistant, lab)
                if len(attached) == 1 and not attached[0]["clipped"]:
                    fix = try_quick_fix(attached[0]["code"], question)
                    if fix and fix != attached[0]["code"]:
                        result["target"] = attached[0]["path"]
                        result["proposal"] = fix
                        result["diff"] = unified(attached[0]["code"], fix)
                        result["text"] += "\n문법 수정안을 만들었습니다. diff를 확인하고 적용하세요."
                return result
            period = answer_period(self.catalogue.stats(), question)
            if period:
                return self.with_attachment(attached, question, assistant, {"text": period, "focus": None, "hits": []})
            if chrome_request(question) and re.search("가이드|방법|예시|예제|어떻게|공통|사용법|다운로드|클릭|드롭다운", question):
                common = preference(question)
                topic = guide.search(question, "selenium", limit=1)
                return {"text": ("Chrome Selenium 기본 방식 · 실행 파일과 das_common.py를 같은 폴더에 두세요." if common else "독립 Chrome Selenium") + "\n" + (topic[0]["answer"] if topic else ""),
                        "example": (topic[0]["code"] if topic else example(common)), "focus":None}
            explained = explain_projects(self.catalogue.stats(), question)
            if explained:
                return self.with_attachment(attached, question, assistant, {"text": explained, "focus": None, "hits": []})
            from app.sql_coach import answer as sql_answer
            sql = sql_answer(question)
            if sql:
                if attached:
                    names = ", ".join(item["path"] for item in attached)
                    sql = {**sql, "text": f"첨부 · {names}\n" + sql["text"], "mentions": [item["path"] for item in attached]}
                return sql
            if assistant.missing_target(question):
                return self.with_attachment(attached, question, assistant,
                                            {"text": assistant.answer(question), "focus": None, "hits": []})
            name = assistant.resolve(question)
            if name:
                defs, calls = assistant.evidence(name)
                groups = (calls, defs) if len(defs) <= 1 and re.search("호출|어디서|사용처", question) else (defs, calls)
                hits = (groups[0][:5] + groups[1][:5])[:5]
            else:
                hits = self.catalogue.search(question, limit=5)
            if name or hits:
                answer = assistant.answer(question)
                return self.with_attachment(attached, question, assistant,
                                            {"text": answer, "focus": assistant.focus, "hits": [asdict(h) for h in hits]})
            topic = guide.search(question, limit=1)
            if topic:
                entry = topic[0]
                return self.with_attachment(attached, question, assistant,
                                            {"text": f"내장 문답 · {entry['title']}\n{entry['answer']}",
                                             "example": entry["code"], "focus": None})
            from app.crawl_coach import coach
            tip = coach(question, code if isinstance(code, str) else "", self.catalogue.stats().get("projects"))
            if tip:
                return self.with_attachment(attached, question, assistant, {"text": tip, "focus": None, "hits": []})
            return self.with_attachment(attached, question, assistant,
                                        {"text": "크롤링 코드에서 근거를 찾지 못했습니다. 함수명, 파일명, 또는 수집·파싱·저장 방식을 적어 주세요."})
        raise ValueError("지원하지 않는 요청입니다.")

    def attachments(self, body):
        mentions = body.get("mentions") or []
        if not isinstance(mentions, list) or len(mentions) > 3:
            raise ValueError("첨부는 3개 파일까지입니다.")
        from app.project import decode, read_preview
        focus = body.get("focus") if isinstance(body.get("focus"), str) else ""
        buffer = body.get("code") if isinstance(body.get("code"), str) else ""
        attached = []
        for item in mentions:
            path = str(item or "")
            raw, clipped = read_preview(self.root.resolve(), path)
            code = buffer if focus == path and buffer and not clipped else decode(raw)
            attached.append({"path": path, "code": code, "clipped": clipped})
        return attached

    def with_attachment(self, attached, question, assistant, result):
        if not attached:
            return result
        result = dict(result)
        names = ", ".join(item["path"] for item in attached)
        result["text"] = f"첨부 · {names}\n" + result.get("text", "")
        result["mentions"] = [item["path"] for item in attached]
        if len(attached) == 1 and not attached[0]["clipped"] and not re.search("traceback|에러|오류|원인", question, re.I):
            proposal = self.revise_code(assistant, question, attached[0]["code"], 1)
            if proposal and proposal["code"] != attached[0]["code"]:
                result["target"] = attached[0]["path"]
                result["proposal"] = proposal["code"]
                result["diff"] = unified(attached[0]["code"], proposal["code"])
                result["text"] = f"첨부 · {names}\n{proposal['text']}\n변경점을 확인하고 적용하세요."
        return result

    def revise_code(self, assistant, question, code, line):
        try:
            reason = "수정안을 확인한 후 적용하세요."
            if re.search("오타|기존.*타임아웃|프로젝트.*타임아웃", question):
                updated, reason = assistant.adapt(code, question)
            elif re.search("추가|삽입|완성", question) and not re.search("상태|인덱스|콜론|괄호", question):
                updated, reason = assistant.insert(code, question, line)
            else:
                updated = suggest(code, question)
        except ValueError:
            return None
        return {"code": updated, "text": reason + "\n" + diagnosis(updated)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, data, mime="application/json"):
        if mime == "application/json":
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        root = getattr(self.server, "web_root", WEB)
        path = urlsplit(self.path).path
        if path.startswith("/guide-image/"):
            if self.headers.get("Host", "").partition(":")[0] not in {"localhost", "127.0.0.1"} or self.headers.get("Sec-Fetch-Site", "none") not in {"same-origin", "none"}:
                return self.respond(403, {"error": "로컬 접속만 허용합니다."})
            try:
                data, mime = self.server.workspace.project_guide.image(path[len("/guide-image/"):])
                return self.respond(200, data, mime)
            except (OSError, ValueError):
                return self.respond(404, {"error": "이미지를 찾지 못했습니다."})
        if self.path == "/das_common.py":
            published = root / "das_common.py"
            source = published if published.is_file() else HOME / "script" / "das_common.py"
            return self.respond(200, source.read_bytes(), "text/plain")
        guide = {"/model-download.html": ("download.html", "text/html"),
                 "/download.css": ("download.css", "text/css")}.get(urlsplit(self.path).path)
        if guide:
            source = HOME / "Model" / guide[0]
            if source.is_file():
                data = source.read_bytes()
                if guide[0] == "download.html":
                    folder = getattr(getattr(self.server, "workspace", None), "studio", None)
                    folder = folder.phi.folder if folder is not None else HOME / "Model"
                    data = annotate_download_html(data.decode("utf-8"), folder).encode("utf-8")
                return self.respond(200, data, guide[1])
        asset = ASSETS.get(urlsplit(self.path).path)
        if asset and (root / asset[0]).is_file():
            return self.respond(200, (root / asset[0]).read_bytes(), asset[1])
        self.respond(404, {"error": "페이지가 없습니다."})

    def do_POST(self):
        if (self.headers.get("Sec-Fetch-Site", "none") not in {"same-origin", "none"}
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("X-PyNote") != "1"
                or self.headers.get("Host", "").partition(":")[0] not in {"localhost", "127.0.0.1"}):
            return self.respond(403, {"error": "로컬 접속만 허용합니다."})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size<=0 or not self.path.startswith("/api/"):
                raise ValueError("요청 경로나 크기를 확인하세요.")
            if size>4_500_000:
                if self.path[5:] not in {"ask","edit","plan","engine-source","engine-preview","engine-edit","engine-plan","engine-route","engine-feedback","engine-propose"}:
                    raise ValueError("요청 크기를 확인하세요.")
                import psutil
                if size*12>psutil.virtual_memory().available:
                    raise ValueError("질문을 처리할 시스템 메모리가 부족합니다. 원문을 자르지 않고 중단했습니다.")
            raw=bytearray()
            while len(raw)<size:
                part=self.rfile.read(min(size-len(raw),65536))
                if not part:raise ValueError("질문이 전부 도착하지 않았습니다.")
                raw.extend(part)
            body=json.loads(raw)
            del raw
            if not isinstance(body, dict):
                raise ValueError("잘못된 요청입니다.")
            result = self.server.workspace.handle(self.path[5:], body)
        except (SyntaxError, ValueError, OSError, RecursionError) as exc:
            from engine.error_codes import error_info
            return self.respond(400, {"error": str(exc)[:300], "error_info": error_info(exc, self.path[5:])})
        except Exception as exc:
            from engine.error_codes import error_info
            return self.respond(500, {"error": "내부 처리 오류가 발생했습니다.", "error_info": error_info(exc, self.path[5:])})
        self.respond(200, result)


class ThreadingHTTPServer(_ThreadingHTTPServer):
    # SO_REUSEADDR on Windows can let two servers bind the same port.
    def server_bind(self):
        if os.name == "nt":
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def bind_server(port, auto_port=False):
    import errno
    try:
        return ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as exc:
        occupied = exc.errno in (errno.EADDRINUSE, 10048) or getattr(exc, "winerror", None) in (10048, 10013)
        if not auto_port or not occupied:
            raise
        return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


@contextmanager
def bind_apache_socket(path, port):
    """Only the local Apache worker group can connect to this socket."""
    from socketserver import ThreadingMixIn, UnixStreamServer

    class UnixHTTPServer(ThreadingMixIn, UnixStreamServer):
        daemon_threads = True
        server_port = port
        server_name = "localhost"

    with UnixHTTPServer(str(path), Handler) as server:
        try:
            path.chmod(0o660)
            yield server
        finally:
            path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="PyNote · 로컬 프로젝트 학습")
    if os.name == "nt" and Path("D:/das").is_dir():
        default_root, default_output = Path("D:/das"), Path("D:/pynote-craweld")
    elif os.name == "nt":
        default_root, default_output = Path("D:/das/PYTHON_AI/source"), Path("D:/das/PYTHON_AI/craweld")
    else:
        default_root, default_output = HOME / "examples" / "das", HOME / "craweld"
    parser.add_argument("--root", type=Path, default=default_root)
    parser.add_argument("--output", type=Path, default=default_output)
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--state", type=Path, default=Path.home() / ".local/share/pynote")
    parser.add_argument("--port", type=int, default=8731)
    parser.add_argument("--auto-port", action="store_true")
    parser.add_argument("--apache-socket", action="store_true", help="Linux Apache용 Unix 소켓")
    parser.add_argument("--scan", action="store_true", help="서버 시작 시 분석")
    parser.add_argument("--no-auto-learn", action="store_true", help="자동 원본 학습 끄기")
    parser.add_argument("--scan-only", action="store_true", help="색인만 갱신하고 종료")
    parser.add_argument("--include-json", action="store_true")
    parser.add_argument("--include-csv", action="store_true")
    parser.add_argument("--max-kb", type=int, default=2000)
    parser.add_argument("--local-url", default=os.environ.get("PYNOTE_LOCAL_URL", ""))
    parser.add_argument("--local-model", default=os.environ.get("PYNOTE_LOCAL_MODEL", "phi4-mini"))
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("포트는 1024~65535 범위로 지정하세요.")
    os.umask(0o077)
    # Runtime is always local-only. Downloads are a separate manual installation step.
    from app.offline import enforce_offline
    apache_socket = None
    if args.apache_socket:
        if os.name != "posix" or args.browser or args.auto_port or args.scan_only:
            parser.error("Apache 소켓은 Linux에서 고정 경로로 실행하세요.")
        managed = HOME / ".pynote" / "linux-test"
        if managed.resolve() != managed or args.state.resolve() != managed / "state":
            parser.error("Apache 소켓은 start_linux.sh --background --apache-socket으로 시작하세요.")
        apache_socket = managed / "apache.sock"
    enforce_offline(str(apache_socket) if apache_socket else None)
    os.environ['PYNOTE_AUTO_DOWNLOAD'] = '0'
    layout = None
    if not args.scan_only:
        layout = prepare(HOME, WEB, extras=(HOME / "script" / "das_common.py",), port=args.port)
    try:
        workspace = Workspace(args.root, args.state, args.output, args.local_url, args.local_model,
                              None if layout is None else layout.model,
                              None if layout is None else layout.web)
    except ValueError as exc:
        parser.error(str(exc))
    if args.scan or args.scan_only:
        workspace.start(options(dict(include_json=args.include_json, include_csv=args.include_csv,
                                     max_bytes=args.max_kb * 1000)), background=not args.scan_only, scan_only=args.scan_only)
    if args.scan_only:
        if workspace.error:
            parser.error(workspace.error)
        print(json.dumps(workspace.stats, ensure_ascii=False))
        return
    listener = bind_apache_socket(apache_socket, args.port) if apache_socket else bind_server(args.port, args.auto_port)
    with listener as server:
        if server.server_port != args.port:
            print(f"포트 {args.port} 사용 중 · {server.server_port}로 자동 변경", flush=True)
            args.port = server.server_port
            layout = prepare(HOME, WEB, port=args.port)
        server.workspace = workspace
        server.web_root = layout.web
        if not args.no_auto_learn:
            workspace.start_auto_learning()
        online = os.environ.get("PYNOTE_FETCHER_ONLINE", "1") == "1"
        print("PyNote 로컬 AI 오프라인 · 입수 공개 URL 조회 " + ("ON" if online else "OFF"), flush=True)
        if args.browser:
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{args.port}")
        report = workspace.diagnose()
        address = str(apache_socket) if apache_socket else f"http://127.0.0.1:{args.port}"
        print(f"PyNote {address} · {workspace.root} · v{report['version']}", flush=True)
        print(f"오프라인 {report['program_mb']}MB · 모델 {layout.model}", flush=True)
        if not report["ok"]:
            print(report["text"], flush=True)
        print(f"웹 {layout.web}", flush=True)
        try:
            server.serve_forever()
        finally:
            from app.ide_runtime import shutdown_runner
            shutdown_runner(workspace.runner)
            workspace.stop_auto_learning()
            workspace.studio.phi.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("종료", flush=True)
    except OSError as exc:
        raise SystemExit(f"서버를 시작하지 못했습니다: {exc}") from exc
