"""Саморазвитие ИИ-ОС: модель предлагает правки своих промптов, описаний инструментов и интерфейса — в песочнице.

Как устроено (подробно для человека — docs/self-improve.md):
  * Песочница — git-репозиторий ROOT/repo (по умолчанию /aios/var/lib/aios/self). Ветка main повторяет то, что
    сейчас работает в системе; каждое предложение — своя ветка p-<id> в копии ROOT/proposals/<id>/tree.
  * Области, которые можно менять (AREAS): prompts/ (дополнения к системному промпту, *.md),
    tools/overrides.json (описания инструментов — не риски и не схемы), ui/ (рабочий стол, /usr/lib/aios-desktop).
  * Защищено (PROTECTED): кодовое слово владельца и его проверка (owner.py, owner_word.json), политика
    подтверждений (confirm_policy.py) и сам механизм саморазвития и отката (selfimprove.py). Их нет среди областей,
    пути с такими именами отклоняются, а перед применением хеши этих файлов сверяются с теми, что были при запуске.
  * Проверки: компиляция .py, разбор .json, тесты tests/*.py из ветки (запускаются от nobody, с тайм-аутом).
  * Применение — глобальное действие (подтверждение «Разрешить» или режим владельца): снапшот btrfs, резервная копия
    заменяемых файлов, запись, повторные проверки и проверка «живости» сервиса; не прошло — автоматический откат.
  * «Стоп» прерывает проверки и применение (с откатом уже записанного).
  * Журнал journal.jsonl — каждое предложение, применение, откат; виден по /self.
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import py_compile
import secrets
import shutil
import subprocess
import tempfile
import time

ROOT = "/aios/var/lib/aios/self"
AREAS_DEFAULT = {"prompts": "/aios/var/lib/aios/prompts", "tools": "/aios/var/lib/aios/tools",
                 "ui": "/aios/sysroot/usr/lib/aios-desktop"}
PROTECTED = ("owner.py", "owner_word.json", "confirm_policy.py", "selfimprove.py")
MAX_FILES = 20
MAX_BYTES = 200_000
TEST_TIMEOUT = 60
TEXT_EXT = (".py", ".md", ".txt", ".json", ".sh", ".qss", ".css", ".svg", ".desktop", ".ini", ".conf", ".yaml")


class SelfError(Exception):
    pass


class Stopped(Exception):
    pass


def sha(path: str) -> str:
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()
    except OSError:
        return ""


def _git_env():
    return dict(os.environ, GIT_AUTHOR_NAME="AIOS", GIT_AUTHOR_EMAIL="aios@localhost", GIT_COMMITTER_NAME="AIOS",
                GIT_COMMITTER_EMAIL="aios@localhost", GIT_TERMINAL_PROMPT="0", HOME=os.environ.get("HOME", "/root"))


def _nobody():
    """preexec: тесты из ветки — от nobody (не root), своя группа процессов."""
    def f():
        os.setsid()
        if os.getuid() == 0:
            os.setgroups([])
            os.setgid(65534)
            os.setuid(65534)
    return f


class SelfImprove:
    def __init__(self, root: str = ROOT, areas: dict | None = None, protected_files: list[str] | None = None,
                 python: str = "python3", clock=time.time):
        self.root, self.areas, self.python, self.clock = root, dict(areas or AREAS_DEFAULT), python, clock
        self.repo = os.path.join(root, "repo")
        self.journal_path = os.path.join(root, "journal.jsonl")
        self.protected_files = list(protected_files or [])
        self.baseline = {p: sha(p) for p in self.protected_files}

    # --- git ---------------------------------------------------------------------------------
    def git(self, *args, cwd=None, check=True) -> str:
        p = subprocess.run(["git", *args], cwd=cwd or self.repo, capture_output=True, text=True, env=_git_env(),
                           timeout=60, errors="replace")
        if check and p.returncode != 0:
            raise SelfError(f"git {' '.join(args[:2])}: {p.stderr.strip()[:300]}")
        return p.stdout

    def _copy_area(self, src: str, dst: str) -> None:
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        os.makedirs(dst, exist_ok=True)
        if not os.path.isdir(src):
            return
        for base, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith(".")]
            for f in files:
                s = os.path.join(base, f)
                if os.path.islink(s) or not f.endswith(TEXT_EXT) or os.path.getsize(s) > MAX_BYTES:
                    continue
                d = os.path.join(dst, os.path.relpath(s, src))
                os.makedirs(os.path.dirname(d), exist_ok=True)
                shutil.copy2(s, d)

    def sync(self) -> None:
        """Ветка main = то, что сейчас работает в системе."""
        if not os.path.isdir(os.path.join(self.repo, ".git")):
            os.makedirs(self.repo, exist_ok=True)
            self.git("init", "-q", "-b", "main")
            open(os.path.join(self.repo, "README"), "w").write("Песочница саморазвития ИИ-ОС (aios.selfimprove)\n")
            os.makedirs(os.path.join(self.repo, "tests"), exist_ok=True)
            open(os.path.join(self.repo, "tests", ".keep"), "w").close()
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "начало песочницы")
        self.git("checkout", "-q", "main")
        for area, live in self.areas.items():
            self._copy_area(live, os.path.join(self.repo, area))
        self.git("add", "-A")
        if self.git("status", "--porcelain").strip():
            self.git("commit", "-q", "-m", "sync: состояние системы")

    # --- журнал ------------------------------------------------------------------------------
    def _log(self, rec: dict) -> None:
        os.makedirs(self.root, exist_ok=True)
        with open(self.journal_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def records(self) -> dict:
        out = {}
        try:
            for ln in open(self.journal_path, encoding="utf-8"):
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                out.setdefault(r["id"], {}).update(r)
        except OSError:
            pass
        return out

    def get(self, pid: str) -> dict:
        r = self.records().get(pid)
        if not r:
            raise SelfError(f"нет предложения {pid}")
        return r

    def listing(self, n: int = 15) -> list[dict]:
        return sorted(self.records().values(), key=lambda r: r.get("ts", 0))[-n:]

    # --- проверки путей и защищённых файлов ----------------------------------------------------
    def check_path(self, path: str) -> str:
        p = posixpath.normpath(str(path or "").strip().lstrip("/"))
        if not p or p.startswith("..") or "/../" in f"/{p}/" or p in (".",):
            raise SelfError(f"недопустимый путь: {path}")
        parts = p.split("/")
        if parts[0] not in list(self.areas) + ["tests"]:
            raise SelfError(f"менять можно только {', '.join(list(self.areas) + ['tests'])}/…: {path}")
        if any(x in PROTECTED or x.startswith(".git") for x in parts):
            raise SelfError(f"защищённый файл — менять нельзя: {path}")
        if parts[0] == "tools" and p != "tools/overrides.json":
            raise SelfError("в tools/ можно менять только tools/overrides.json (описания инструментов)")
        if not p.endswith(TEXT_EXT):
            raise SelfError(f"только текстовые файлы ({', '.join(TEXT_EXT)}): {path}")
        return p

    def protected_ok(self) -> tuple[bool, list[str]]:
        bad = [p for p in self.protected_files if sha(p) != self.baseline.get(p)]
        return not bad, bad

    # --- проверки содержимого -------------------------------------------------------------------
    def _run_test(self, argv, cwd, env, cancel_check, timeout=TEST_TIMEOUT) -> tuple[int, str]:
        with tempfile.TemporaryFile("w+") as out:
            p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, text=True,
                                 preexec_fn=_nobody())
            t0 = self.clock()
            while p.poll() is None:
                try:
                    if cancel_check:
                        cancel_check()
                except BaseException:
                    p.kill()
                    p.wait()
                    raise
                if time.time() - t0 > timeout:
                    p.kill()
                    p.wait()
                    return 124, f"тайм-аут {timeout} с"
                time.sleep(0.1)
            out.seek(0)
            return p.returncode, out.read()[-1500:]

    def checks(self, tree: str, files: list[str], cancel_check=None, live: bool = False) -> dict:
        """Компиляция .py, разбор .json, tests/*.py. {"ok", "log": [..]}"""
        log, ok = [], True
        for rel in files:
            if rel.startswith("tests/") and live:
                continue
            path = os.path.join(tree, rel) if not live else self.live_path(rel)
            if not os.path.exists(path):
                continue
            try:
                if rel.endswith(".py"):
                    py_compile.compile(path, cfile=os.path.join(tempfile.gettempdir(), "aios-self-check.pyc"),
                                       doraise=True)
                elif rel.endswith(".json"):
                    json.load(open(path, encoding="utf-8"))
                log.append(f"ok {rel}")
            except (py_compile.PyCompileError, ValueError, SyntaxError) as exc:
                ok = False
                log.append(f"ОШИБКА {rel}: {str(exc)[:300]}")
        tdir = os.path.join(tree, "tests")
        tests = sorted(f for f in os.listdir(tdir) if f.endswith(".py")) if os.path.isdir(tdir) else []
        env = {"PATH": "/usr/bin:/bin", "AIOS_SELF_TREE": tree, "PYTHONDONTWRITEBYTECODE": "1",
               "AIOS_SELF_LIVE": "1" if live else "0",
               **{f"AIOS_SELF_{k.upper()}": (v if live else os.path.join(tree, k)) for k, v in self.areas.items()}}
        for t in tests:
            rc, out = self._run_test([self.python, os.path.join(tdir, t)], tree, env, cancel_check)
            if rc != 0:
                ok = False
                log.append(f"тест {t}: ПРОВАЛ (код {rc}) {out.strip()[-400:]}")
            else:
                log.append(f"тест {t}: ok")
        return {"ok": ok, "log": log}

    def live_path(self, rel: str) -> str:
        area, _, sub = rel.partition("/")
        return os.path.join(self.areas[area], sub)

    # --- предложить ----------------------------------------------------------------------------
    def propose(self, title: str, changes: list[dict], reason: str = "", cancel_check=None) -> dict:
        if not isinstance(changes, list) or not changes:
            raise SelfError("нет изменений")
        if len(changes) > MAX_FILES:
            raise SelfError(f"слишком много файлов (> {MAX_FILES})")
        norm = [(self.check_path(c.get("path")), c) for c in changes]
        self.sync()
        pid = secrets.token_hex(3)
        pdir = os.path.join(self.root, "proposals", pid)
        tree = os.path.join(pdir, "tree")
        os.makedirs(pdir, exist_ok=True)
        self.git("clone", "-q", "--local", self.repo, tree, cwd=self.root)
        self.git("checkout", "-q", "-b", f"p-{pid}", cwd=tree)
        files = []
        for rel, c in norm:
            path = os.path.join(tree, rel)
            if c.get("delete"):
                if os.path.exists(path):
                    os.remove(path)
                files.append(rel)
                continue
            if "content" in c:
                new = str(c["content"])
            elif "find" in c:
                try:
                    cur = open(path, encoding="utf-8").read()
                except OSError:
                    raise SelfError(f"нет файла {rel} для правки find/replace") from None
                if str(c["find"]) not in cur:
                    raise SelfError(f"в {rel} не найден фрагмент для замены")
                new = cur.replace(str(c["find"]), str(c.get("replace", "")), 1)
            else:
                raise SelfError(f"{rel}: нужно content, find/replace или delete")
            if len(new.encode()) > MAX_BYTES:
                raise SelfError(f"{rel}: файл больше {MAX_BYTES} байт")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w", encoding="utf-8").write(new)
            files.append(rel)
        self.git("add", "-A", cwd=tree)
        if not self.git("status", "--porcelain", cwd=tree).strip():
            shutil.rmtree(pdir, ignore_errors=True)
            raise SelfError("изменения совпадают с текущими файлами")
        self.git("commit", "-q", "-m", f"{title[:120]}\n\n{reason[:2000]}", cwd=tree)
        self.git("push", "-q", "origin", f"p-{pid}", cwd=tree)
        diff = self.git("diff", f"main..p-{pid}")
        open(os.path.join(pdir, "diff.patch"), "w", encoding="utf-8").write(diff)
        try:
            chk = self.checks(tree, files, cancel_check)
        except Stopped:
            chk = {"ok": False, "log": ["остановлено пользователем"]}
        rec = {"id": pid, "ts": self.clock(), "title": title[:200], "reason": reason[:1000], "files": files,
               "status": "proposed" if chk["ok"] else "tests_failed", "checks": chk["log"]}
        self._log(rec)
        return rec | {"diff": diff}

    # --- применить / откатить ----------------------------------------------------------------------
    def apply(self, pid: str, snapshot, cancel_check=None, health=None) -> dict:
        """snapshot(label) → {"ok", "name"}; health(files) → (ok, текст); cancel_check() бросает при «стоп»."""
        r = self.get(pid)
        if r.get("status") != "proposed":
            raise SelfError(f"предложение {pid} в состоянии «{r.get('status')}» — применять нельзя")
        ok, bad = self.protected_ok()
        if not ok:
            self._log({"id": pid, "status": "refused", "note": "изменены защищённые файлы: " + ", ".join(bad)})
            raise SelfError("защищённые файлы изменены после запуска (" + ", ".join(map(os.path.basename, bad)) +
                            ") — саморазвитие отключено до перезапуска/проверки")
        tree = os.path.join(self.root, "proposals", pid, "tree")
        self.sync()
        # main мог уйти вперёд: применяем только если файлы в системе такие же, как при предложении
        base = self.git("merge-base", "main", f"p-{pid}").strip()
        moved = [f for f in r["files"] if self.git("diff", "--name-only", base, "main", "--", f).strip()]
        if moved:
            raise SelfError("эти файлы изменились с момента предложения: " + ", ".join(moved) + " — предложите заново")
        chk = self.checks(tree, r["files"], cancel_check)
        if not chk["ok"]:
            self._log({"id": pid, "status": "tests_failed", "checks": chk["log"]})
            raise SelfError("проверки не прошли: " + "; ".join(chk["log"])[-600:])
        snap = snapshot(f"self-{pid}")
        if not snap.get("ok"):
            raise SelfError(f"снапшот не сделан ({snap.get('error')}) — без снапшота не применяю")
        bdir = os.path.join(self.root, "proposals", pid, "backup")
        shutil.rmtree(bdir, ignore_errors=True)
        live_files = [f for f in r["files"] if not f.startswith("tests/")]
        absent = []
        for rel in live_files:
            lp = self.live_path(rel)
            if os.path.exists(lp):
                os.makedirs(os.path.dirname(os.path.join(bdir, rel)), exist_ok=True)
                shutil.copy2(lp, os.path.join(bdir, rel))
            else:
                absent.append(rel)
        os.makedirs(bdir, exist_ok=True)
        json.dump({"absent": absent}, open(os.path.join(bdir, ".meta.json"), "w"))
        written, why = [], ""
        try:
            for rel in live_files:
                if cancel_check:
                    cancel_check()
                src, lp = os.path.join(tree, rel), self.live_path(rel)
                if os.path.exists(src):
                    os.makedirs(os.path.dirname(lp), exist_ok=True)
                    tmp = lp + ".aios-self.tmp"
                    shutil.copy2(src, tmp)
                    os.replace(tmp, lp)
                elif os.path.exists(lp):
                    os.remove(lp)
                written.append(rel)
            post = self.checks(tree, r["files"], cancel_check, live=True)
            hok, htxt = health(live_files) if health else (True, "")
            if not post["ok"] or not hok:
                why = "; ".join([x for x in post["log"] if "ОШИБКА" in x or "ПРОВАЛ" in x] + ([htxt] if not hok else []))
        except Stopped:
            why = "остановлено пользователем"
        except Exception as exc:  # noqa: BLE001
            why = f"сбой при применении: {exc}"
        if why:
            self._restore(pid, written)
            rec = {"id": pid, "status": "rolled_back", "snapshot": snap.get("name"), "note": why[:800],
                   "ts_apply": self.clock()}
            self._log(rec)
            return self.get(pid)
        self._merge(pid)
        rec = {"id": pid, "status": "applied", "snapshot": snap.get("name"), "ts_apply": self.clock(),
               "note": "; ".join(post["log"])[-400:] + (f"; {htxt}" if htxt else "")}
        self._log(rec)
        return self.get(pid)

    def _merge(self, pid) -> None:
        """Ветку предложения — в main (main = система). main ушёл вперёд из-за sync — обычное слияние."""
        if self.git("merge", "-q", "--ff-only", f"p-{pid}", check=False) is None:
            return
        if self.git("rev-parse", "HEAD").strip() != self.git("rev-parse", f"p-{pid}").strip():
            self.git("merge", "-q", "--no-edit", f"p-{pid}", check=False)

    def _restore(self, pid: str, files: list[str]) -> None:
        bdir = os.path.join(self.root, "proposals", pid, "backup")
        try:
            absent = json.load(open(os.path.join(bdir, ".meta.json"))).get("absent", [])
        except (OSError, ValueError):
            absent = []
        for rel in files:
            lp, bp = self.live_path(rel), os.path.join(bdir, rel)
            if rel in absent:
                if os.path.exists(lp):
                    os.remove(lp)
            elif os.path.exists(bp):
                tmp = lp + ".aios-self.tmp"
                shutil.copy2(bp, tmp)
                os.replace(tmp, lp)

    def rollback(self, pid: str) -> dict:
        r = self.get(pid)
        if r.get("status") != "applied":
            raise SelfError(f"предложение {pid} не применено (состояние «{r.get('status')}»)")
        self._restore(pid, [f for f in r["files"] if not f.startswith("tests/")])
        self._log({"id": pid, "status": "reverted", "ts_revert": self.clock()})
        self.sync()
        return self.get(pid)


STATUS_RU = {"proposed": "предложено, проверки пройдены", "tests_failed": "проверки не прошли",
             "applied": "применено", "rolled_back": "автооткат", "reverted": "откачено", "refused": "отклонено"}


def render(recs: list[dict]) -> str:
    if not recs:
        return "Журнал саморазвития пуст."
    lines = []
    for r in recs:
        t = time.strftime("%d.%m %H:%M", time.localtime(r.get("ts", 0)))
        s = STATUS_RU.get(r.get("status"), r.get("status"))
        lines.append(f"[{r['id']}] {t} — {r.get('title', '')}: {s}; файлы: {', '.join(r.get('files', []))}"
                     + (f"; снапшот {r['snapshot']}" if r.get("snapshot") else "")
                     + (f"; {r['note']}" if r.get("note") else ""))
    return "\n".join(lines)
