#!/usr/bin/env python3
"""Заглушка API aiosd для предпросмотра рабочего стола на сборочной машине (без модели). Порт 9080."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

T = []
LANG = {"v": "ru"}
LAYOUT = {"v": ["us", "ru"], "i": 0}
CONF = {"level": "normal"}
PENDING = {}
MODELS = ["free", "free_strong"] + [f"provider-{i}/very-long-model-name-{i}-instruct-2026" for i in range(40)]


def add(role, text, **kw):
    T.append({"n": len(T) + 1, "role": role, "text": text, **kw})


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def j(self, o, code=200):
        b = json.dumps(o, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/api/status":
            return self.j({"aiosd": "0.4.0-preview", "kernel": "6.18.65-aios", "hostname": "aios", "cpus": 4,
                           "ip": ["10.0.2.15/24"], "memory": {"MemTotal_MiB": 5938, "MemAvailable_MiB": 4630},
                           "engine_backend": "builtin", "engine_url": "http://127.0.0.1:8080/v1",
                           "model_connected": True, "models": ["Qwen3-8B-Q4_K_M.gguf"], "lang": LANG["v"],
                           "model_choice": "small", "installed_models": [{"name": "Qwen3-8B-Q4_K_M.gguf"}],
                           "snapshots": ["@snap-20261129-064501-boot", "@snap-20261129-070210-tool-shell",
                                         "@snap-20261129-071500-desktop"], "build_commit": "preview",
                           "keyboard": {"layouts": LAYOUT["v"], "hotkey": "alt_shift"},
                           "model_label": "9router · free", "confirm_level": CONF["level"]})
        if p == "/api/models":
            return self.j({"active": "free", "label": "9router · free", "backend": "openai", "models": MODELS})
        if p == "/api/catalog":
            return self.j({"recommendation": {"model_id": "qwen3-8b", "reasons": ["ОЗУ 6 ГБ: Qwen3-Next нужно ≥ 24 ГБ"]},
                           "models": {}, "choice": "small"})
        if p == "/api/transcript":
            since = int((self.path.partition("since=")[2] or "0").split("&")[0] or 0)
            return self.j({"entries": [e for e in T if e["n"] > since]})
        if p == "/api/snapshots":
            return self.j({"snapshots": []})
        self.j({"error": "nf"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        p = self.path
        if p == "/chat":
            m = body.get("message", "")
            if m.startswith("/layout"):
                if "next" in m:
                    LAYOUT["i"] = (LAYOUT["i"] + 1) % 2
                    open("/var/aios-iso/desk/sysroot/run/aios/layout", "w").write(LAYOUT["v"][LAYOUT["i"]].upper() + "\n")
                return self.j({"reply": "Раскладки: Английская (US), Русская; переключение: Alt+Shift", "tool_calls": []})
            if m.startswith("/"):
                return self.j({"reply": "ok", "tool_calls": []})
            add("user", m)
            time.sleep(12 if "wait" in m else 1.5)
            if "калькулятор" in m.lower() or "calc" in m:
                calls = [{"tool": "snapshot_create", "args": {"label": "before-apk"}, "exit_code": 0,
                          "result": '{"ok": true, "name": "@snap-20261129-105501-tool-pkg_install"}'},
                         {"tool": "pkg_install", "args": {"packages": ["gnome-calculator"]}, "exit_code": 0,
                          "snapshot": "@snap-20261129-105501-tool-pkg_install",
                          "result": '{"ok": true, "installed": ["gnome-calculator"], "deps": 14, "size_mb": 21.4}'}]
                r = "Готово: Калькулятор установлен, он в меню «Пуск» → «Стандартные»."
                add("ai", r, tool_calls=calls)
                return self.j({"reply": r, "tool_calls": calls})
            if "удали" in m.lower() or "remove" in m:
                PENDING["a1b2c3"] = "vlc"
                calls = [{"tool": "pkg_remove", "args": {"packages": ["vlc"]}, "pending": "a1b2c3",
                          "result": "Удаление пакета vlc. Действие ждёт подтверждения пользователя (id a1b2c3)."}]
                r = "Удаление пакета — глобальное изменение. Нажмите «Разрешить», чтобы удалить VLC."
                add("ai", r, tool_calls=calls)
                return self.j({"reply": r, "tool_calls": calls})
            calls = [{"tool": "shell", "args": {"cmd": "free -m"}, "exit_code": 0, "result": "              total   used   free\nMem:           5938   1308   4630"}]
            r = ("Свободно **4,6 ГБ** из 5,9 ГБ оперативной памяти.\n\n- занято системой и рабочим столом: ~1,3 ГБ\n"
                 "- модель Qwen3-8B читается с диска через mmap\n\nМогу показать, какие процессы занимают больше всего памяти.")
            add("ai", r, tool_calls=calls, speed={"gen_tok_s": 4.2})
            return self.j({"reply": r, "tool_calls": calls, "speed": {"gen_tok_s": 4.2}})
        if p == "/api/layout":
            if "next" in body.get("args", []):
                LAYOUT["i"] = (LAYOUT["i"] + 1) % 2
                open("/var/aios-iso/desk/sysroot/run/aios/layout", "w").write(LAYOUT["v"][LAYOUT["i"]].upper() + "\n")
            return self.j({"reply": "Раскладки: Английская (US), Русская; переключение: Alt+Shift"})
        if p == "/api/confirm":
            pid = body.get("id")
            if PENDING.pop(pid, None) is None:
                return self.j({"reply": "Нет ожидающего действия."})
            if body.get("approve"):
                time.sleep(1)
                calls = [{"tool": "pkg_remove", "args": {"packages": ["vlc"]}, "exit_code": 0,
                          "snapshot": "@snap-x", "result": '{"ok": true, "removed": ["vlc"]}'}]
                add("ai", "Готово.", tool_calls=calls, resolved=pid)
            else:
                add("ai", "Отменено: pkg_remove.", tool_calls=[], resolved=pid)
            return self.j({"reply": "ok"})
        if p == "/api/confirm_level":
            CONF["level"] = body.get("level", "normal")
            return self.j({"message": "Подтверждения: " + CONF["level"]})
        if p == "/api/stop":
            print("STOP", flush=True)
            return self.j({"stopped": False, "connections": 0, "processes": 0})
        if p == "/api/reset":
            return self.j({"reply": "История диалога очищена."})
        if p == "/api/lang":
            LANG["v"] = body.get("lang", "ru")
            return self.j({"message": "ok"})
        return self.j({"message": "ok (preview)"})


ThreadingHTTPServer(("127.0.0.1", 9080), H).serve_forever()
