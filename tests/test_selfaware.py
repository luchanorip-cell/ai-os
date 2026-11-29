import copy
import json

import pytest

from aios import selfaware as sa

OS_RELEASE = '''# comment
NAME="ИИ-ОС"
VERSION_ID='0.9.2'
PRETTY_NAME="ИИ-ОС 0.9.2 (test)"

ID=aios
'''
MEMINFO = "MemTotal:       33554432 kB\nMemFree:         1000 kB\nMemAvailable:   16777216 kB\nSwapTotal: 0 kB\n"
CPUINFO = """processor\t: 0
model name\t: AMD Ryzen 9 7950X 16-Core Processor
physical id\t: 0
core id\t\t: 0
flags\t\t: fpu sse2 avx avx2 avx512f avx512bw hypervisor

processor\t: 1
model name\t: AMD Ryzen 9 7950X 16-Core Processor
physical id\t: 0
core id\t\t: 0
flags\t\t: fpu sse2 avx avx2 avx512f

processor\t: 2
model name\t: AMD Ryzen 9 7950X 16-Core Processor
physical id\t: 0
core id\t\t: 1
flags\t\t: fpu sse2 avx avx2 avx512f

processor\t: 3
model name\t: AMD Ryzen 9 7950X 16-Core Processor
physical id\t: 0
core id\t\t: 1
flags\t\t: fpu
"""


def tool(name, category, risk, snap=False, desc="описание"):
    return {"name": name, "category": category, "risk": risk, "description": desc, "snapshot_first": snap, "extra": 1}


TOOLS = [
    tool("files_read", "files", "safe", desc="Прочитать файл"),
    tool("files_write", "files", "moderate", desc="Записать файл"),
    tool("files_delete", "files", "dangerous", True, "Удалить файл"),
    tool("net_info", "network", "safe"),
    tool("snapshot_rollback", "snapshots", "dangerous", True),
    tool("system_whoami", "system", "safe"),
]


def facts(**over):
    kw = dict(
        os_release=OS_RELEASE, kernel="6.12.8-aios", hostname="aios-box", meminfo=MEMINFO, cpuinfo=CPUINFO,
        dmi_vendor="Microsoft Corporation", dmi_product="Virtual Machine", cmdline="quiet aios.mode=live console=ttyS0",
        network=[{"name": "eth0", "addresses": ["192.168.1.5", "fe80::1"]}], disk_free_bytes=100 * sa.GIB, vram_bytes=0,
        engine={"backend": "builtin", "model": "qwen3-8b", "ctx": 8192, "token": "SECRETTOKEN"},
        snapshots=[{"label": "s%d" % i, "created": "2026-11-2%dT10:00:00" % i, "x": 1} for i in range(7)],
        actions=[{"time": "2026-11-28T10:%02d" % i, "tool": "files_read", "summary": "act %d" % i, "ok": i % 2 == 0, "y": 2} for i in range(12)],
        tools=TOOLS, settings=None, now="2026-11-28T12:00:00",
    )
    kw.update(over)
    return sa.build_facts(**kw)


def test_constants():
    assert sa.GIB == 1024 ** 3 and sa.MIN_PROMPT_CHARS == 2000
    assert sa.CATEGORY_ORDER == ["files", "process", "service", "network", "packages", "gui", "logs", "snapshots", "settings", "hardware", "system", "memory"]
    assert sa.ENGINE_ALLOWED_KEYS == ("backend", "model", "model_file", "base_url", "ctx", "n_cpu_moe", "threads", "mlock", "status")
    assert issubclass(sa.SelfAwareError, Exception)


def test_parse_os_release():
    r = sa.parse_os_release(OS_RELEASE)
    assert r == {"NAME": "ИИ-ОС", "VERSION_ID": "0.9.2", "PRETTY_NAME": "ИИ-ОС 0.9.2 (test)", "ID": "aios"}
    assert sa.parse_os_release("") == {}


def test_parse_meminfo():
    assert sa.parse_meminfo(MEMINFO) == {"total_bytes": 33554432 * 1024, "available_bytes": 16777216 * 1024}
    assert sa.parse_meminfo("MemTotal: 1024 kB") == {"total_bytes": 1048576, "available_bytes": 1048576}
    with pytest.raises(sa.SelfAwareError):
        sa.parse_meminfo("MemFree: 1 kB")


def test_parse_cpuinfo():
    r = sa.parse_cpuinfo(CPUINFO)
    assert r == {"model": "AMD Ryzen 9 7950X 16-Core Processor", "logical_threads": 4, "physical_cores": 2,
                 "avx2": True, "avx512": True, "hypervisor": True}


def test_parse_cpuinfo_without_ids_and_flags():
    r = sa.parse_cpuinfo("processor : 0\nmodel name : X\nflags : sse2 avx\nprocessor : 1\nflags : sse2\n")
    assert r["logical_threads"] == 2 and r["physical_cores"] == 2
    assert r["avx2"] is False and r["avx512"] is False and r["hypervisor"] is False and r["model"] == "X"
    assert sa.parse_cpuinfo("processor : 0\n")["model"] == "unknown"
    assert len(sa.parse_cpuinfo("processor : 0\nmodel name : " + "z" * 200)["model"]) == 80
    with pytest.raises(sa.SelfAwareError):
        sa.parse_cpuinfo("  \n")


@pytest.mark.parametrize("flag,vendor,product,kind,platform", [
    (True, "Microsoft Corporation", "Virtual Machine", "vm", "hyper-v"),
    (False, "QEMU", "Standard PC (Q35 + ICH9, 2009)", "vm", "qemu"),
    (True, "Red Hat", "KVM", "vm", "qemu"),
    (True, "VMware, Inc.", "VMware7,1", "vm", "vmware"),
    (True, "innotek GmbH", "VirtualBox", "vm", "virtualbox"),
    (True, "ACME", "Box", "vm", "unknown-vm"),
    (False, "ASUS", "ROG STRIX", "baremetal", "baremetal"),
    (False, "", "", "baremetal", "baremetal"),
])
def test_detect_environment(flag, vendor, product, kind, platform):
    assert sa.detect_environment(hypervisor_flag=flag, dmi_vendor=vendor, dmi_product=product) == {"kind": kind, "platform": platform}


def test_parse_cmdline():
    r = sa.parse_cmdline("quiet aios.mode=install-text root=/dev/sda1 x=1 x=2")
    assert r["mode"] == "install-text"
    assert r["params"] == {"quiet": True, "aios.mode": "install-text", "root": "/dev/sda1", "x": "2"}
    assert sa.parse_cmdline("quiet") == {"mode": "normal", "params": {"quiet": True}}
    assert sa.parse_cmdline("") == {"mode": "normal", "params": {}}


def test_sanitize_engine():
    src = {"backend": "openai", "base_url": "https://user:pw@api.example.com:8443/v1?key=abc#frag", "token": "SECRET",
           "api_key": "S2", "token_file": "/etc/x", "model": "gpt", "ctx": None, "status": "ok"}
    before = copy.deepcopy(src)
    r = sa.sanitize_engine(src)
    assert r == {"backend": "openai", "base_url": "https://api.example.com:8443/v1", "model": "gpt", "status": "ok"}
    assert src == before
    text = json.dumps(r)
    for bad in ("SECRET", "S2", "pw", "user", "abc"):
        assert bad not in text
    assert sa.sanitize_engine({"base_url": "http://localhost:8080"}) == {"base_url": "http://localhost:8080"}


def test_build_facts_structure():
    f = facts()
    assert set(f) == {"identity", "host", "hardware", "engine", "boot_mode", "tools", "permissions", "snapshots", "actions", "now"}
    assert f["identity"] == {"name": "ИИ-ОС", "version": "0.9.2", "pretty": "ИИ-ОС 0.9.2 (test)", "kernel": "6.12.8-aios"}
    assert f["host"] == {"hostname": "aios-box", "environment": {"kind": "vm", "platform": "hyper-v"},
                         "network": [{"name": "eth0", "addresses": ["192.168.1.5", "fe80::1"]}]}
    assert f["hardware"] == {"cpu_model": "AMD Ryzen 9 7950X 16-Core Processor", "cores": 2, "threads": 4, "avx2": True,
                             "avx512": True, "ram_bytes": 32 * sa.GIB, "ram_available_bytes": 16 * sa.GIB, "vram_bytes": 0,
                             "disk_free_bytes": 100 * sa.GIB}
    assert f["engine"] == {"backend": "builtin", "model": "qwen3-8b", "ctx": 8192}
    assert f["boot_mode"] == "live" and f["now"] == "2026-11-28T12:00:00"
    assert "SECRETTOKEN" not in json.dumps(f)


def test_build_facts_tools_permissions():
    f = facts()
    assert f["tools"][0] == {"name": "files_read", "category": "files", "risk": "safe", "description": "Прочитать файл", "snapshot_first": False}
    assert [t["name"] for t in f["tools"]] == [t["name"] for t in TOOLS]
    assert f["permissions"] == {"auto_approve_moderate": False, "lab": False, "confirm_risks": ["moderate", "dangerous"],
                                "snapshot_before": ["files_delete", "snapshot_rollback"]}
    g = facts(settings={"auto_approve_moderate": True, "lab": True})
    assert g["permissions"]["confirm_risks"] == ["dangerous"] and g["permissions"]["lab"] is True


def test_build_facts_limits_and_order():
    f = facts()
    assert [s["label"] for s in f["snapshots"]] == ["s6", "s5", "s4", "s3", "s2"]
    assert set(f["snapshots"][0]) == {"label", "created"}
    assert [a["summary"] for a in f["actions"]] == ["act %d" % i for i in range(11, 1, -1)]
    assert set(f["actions"][0]) == {"time", "tool", "summary", "ok"}


def test_build_facts_defaults_and_errors():
    f = facts(os_release="ID=x\n", snapshots=[], actions=[], tools=[], vram_bytes=0)
    assert f["identity"]["version"] == "dev" and f["identity"]["pretty"] == "ИИ-ОС"
    assert facts(os_release='NAME="Foo"\n')["identity"]["pretty"] == "Foo"
    for bad in ({"now": ""}, {"disk_free_bytes": -1}, {"vram_bytes": -1}):
        with pytest.raises(sa.SelfAwareError):
            facts(**bad)


def test_build_facts_does_not_mutate_inputs():
    tools = copy.deepcopy(TOOLS)
    net = [{"name": "eth0", "addresses": ["1.1.1.1"]}]
    f = facts(tools=tools, network=net)
    f["host"]["network"][0]["addresses"].append("x")
    f["tools"][0]["name"] = "zzz"
    assert net == [{"name": "eth0", "addresses": ["1.1.1.1"]}] and tools == TOOLS


HEADERS = ["## Кто ты", "## Система", "## Железо", "## Движок", "## Инструменты", "## Права и подтверждения",
           "## Последние действия", "## Снапшоты", "## Правила"]


def test_prompt_structure():
    p = sa.build_system_prompt(facts())
    assert p.startswith("Ты — ИИ-ОС")
    pos = [p.index(h) for h in HEADERS]
    assert pos == sorted(pos)
    for needle in ("0.9.2", "6.12.8-aios", "aios-box", "виртуальная машина (Hyper-V)", "eth0", "192.168.1.5",
                   "AMD Ryzen 9 7950X", "AVX2: да", "AVX-512: да", "32.0 ГиБ", "16.0 ГиБ", "100.0 ГиБ", "builtin",
                   "qwen3-8b", "- files_read [files, safe]: Прочитать файл", "- files_delete [files, dangerous]: Удалить файл",
                   "moderate, dangerous", "files_delete, snapshot_rollback", "act 11", "files_read: ок", "files_read: ошибка",
                   "- 2026-11-26T10:00:00 s6", "live"):
        assert needle in p, needle
    assert "act 1\n" not in p and "act 0" not in p
    assert "SECRETTOKEN" not in p
    assert p.count("- Не раскрывай") >= 1 and "снапшот" in p and "языке пользователя" in p


def test_prompt_environment_texts():
    p = sa.build_system_prompt(facts(dmi_vendor="ASUS", dmi_product="X", cpuinfo="processor : 0\nflags : sse2\n"))
    assert "физическое железо" in p and "AVX2: нет" in p and "AVX-512: нет" in p
    q = sa.build_system_prompt(facts(dmi_vendor="x", dmi_product="y"))
    assert "виртуальная машина (неизвестный гипервизор)" in q


def test_prompt_empty_sections_and_external_engine():
    f = facts(snapshots=[], actions=[], network=[], engine={"backend": "openai", "base_url": "https://u:p@api.x.com/v1", "model": "m"})
    p = sa.build_system_prompt(f)
    assert p.split("## Последние действия")[1].split("## Снапшоты")[0].strip() == "нет"
    assert p.split("## Снапшоты")[1].split("## Правила")[0].strip() == "нет"
    assert "Сеть: нет" in p and "openai" in p and "https://api.x.com/v1" in p and "u:p" not in p


def test_prompt_is_deterministic():
    assert sa.build_system_prompt(facts()) == sa.build_system_prompt(facts())


def test_prompt_compression_steps():
    many = [tool("tool_%02d" % i, "files", "safe", desc="d" * 60) for i in range(40)]
    f = facts(tools=many, actions=[{"time": "2026-11-28T10:%02d" % i, "tool": "t", "summary": "s" * 80, "ok": True} for i in range(10)])
    full = sa.build_system_prompt(f, max_chars=100000)
    sizes = []
    for limit in (len(full), len(full) - 1, 4000, 3000, 2000):
        p = sa.build_system_prompt(f, max_chars=limit)
        assert len(p) <= limit
        for h in HEADERS:
            assert h in p
        for must in ("Ты — ИИ-ОС", "## Правила", "- Отвечай на языке пользователя.", "aios-box", "0.9.2", "qwen3-8b", "moderate, dangerous"):
            assert must in p
        sizes.append(p)
    assert sizes[0] == full
    assert "s" * 80 not in sizes[-1] and "Доступно инструментов: 40" in sizes[-1]


def test_prompt_drops_oldest_actions_first():
    f = facts(tools=[tool("t%02d" % i, "files", "safe", desc="d" * 80) for i in range(30)])
    full = sa.build_system_prompt(f, max_chars=100000)
    p = sa.build_system_prompt(f, max_chars=len(full) - 10)
    assert "act 11" in p and "act 2\n" not in p
    assert "- t00 [files, safe]" in p


def test_prompt_compact_tools_form():
    many = [tool("tool_%02d" % i, "files", "safe", desc="d" * 200) for i in range(40)]
    f = facts(tools=many, actions=[], snapshots=[])
    p = sa.build_system_prompt(f, max_chars=2000)
    assert len(p) <= 2000
    assert "Доступно инструментов: 40" in p
    assert "[files, safe]" not in p


def test_prompt_argument_errors():
    f = facts()
    with pytest.raises(sa.SelfAwareError):
        sa.build_system_prompt(f, lang="en")
    with pytest.raises(sa.SelfAwareError):
        sa.build_system_prompt(f, max_chars=1999)


def test_prompt_too_long_raises():
    f = facts(hostname="h" * 3000)
    with pytest.raises(sa.SelfAwareError):
        sa.build_system_prompt(f, max_chars=2000)


def test_fingerprint():
    a = sa.prompt_fingerprint("abc")
    assert a == "ba7816bf8f01cfea" and len(a) == 16
    assert sa.prompt_fingerprint("abd") != a


def test_changed_sections_basic():
    f = facts()
    assert sa.changed_sections(f, copy.deepcopy(f)) == []
    g = copy.deepcopy(f)
    g["now"] = "2030"
    assert sa.changed_sections(f, g) == []
    g["engine"]["model"] = "other"
    g["actions"].insert(0, {"time": "2026-11-28T13:00", "tool": "x", "summary": "y", "ok": True})
    g["permissions"]["lab"] = True
    assert sa.changed_sections(f, g) == ["actions", "engine", "permissions"]


def test_changed_sections_hardware_drift():
    f = facts()
    g = copy.deepcopy(f)
    g["hardware"]["ram_available_bytes"] = int(f["hardware"]["ram_available_bytes"] * 1.1)
    g["hardware"]["disk_free_bytes"] = int(f["hardware"]["disk_free_bytes"] * 0.9)
    assert sa.changed_sections(f, g) == []
    g["hardware"]["ram_available_bytes"] = int(f["hardware"]["ram_available_bytes"] * 0.5)
    assert sa.changed_sections(f, g) == ["hardware"]
    h = copy.deepcopy(f)
    h["hardware"]["ram_bytes"] += 1
    assert sa.changed_sections(f, h) == ["hardware"]
    z = copy.deepcopy(f)
    z["hardware"]["disk_free_bytes"] = 0
    y = copy.deepcopy(z)
    y["hardware"]["disk_free_bytes"] = 1
    assert sa.changed_sections(z, y) == ["hardware"]


def test_who_am_i():
    t = sa.who_am_i(facts())
    assert len(t.splitlines()) <= 12
    for needle in ("ИИ-ОС", "0.9.2", "Hyper-V", "aios-box", "AMD Ryzen 9 7950X", "qwen3-8b", "6", "moderate, dangerous"):
        assert needle in t, needle


def test_can_do():
    t = sa.can_do(facts())
    lines = t.splitlines()
    assert lines[0] == "files: files_read, files_write, files_delete"
    assert lines[1] == "network: net_info"
    assert lines[2] == "snapshots: snapshot_rollback"
    assert lines[3] == "system: system_whoami"
    assert lines[-1] == "Требуют подтверждения: files_write, files_delete, snapshot_rollback"
    assert len(lines) == 5
    g = facts(settings={"auto_approve_moderate": True})
    assert sa.can_do(g).splitlines()[-1] == "Требуют подтверждения: files_delete, snapshot_rollback"
    assert sa.can_do(facts(tools=[])).splitlines() == ["Требуют подтверждения: нет"]


@pytest.mark.parametrize("line,expected", [
    ("/who", "who"), ("  /WHOAMI ", "who"), ("/кто", "who"), ("/Кто   ты", "who"), ("/кто я", "who"), ("/я", "who"),
    ("/can", "can"), ("/умеешь", "can"), ("/что  умеешь", "can"),
    ("who", None), ("/кто ты такой", None), ("", None), ("/model", None),
])
def test_parse_who_command(line, expected):
    assert sa.parse_who_command(line) == expected


def test_whoami_tool_result():
    f = facts()
    r = sa.whoami_tool_result(f)
    assert r == {"topic": "who", "text": sa.who_am_i(f), "facts": f}
    c = sa.whoami_tool_result(f, "can")
    assert c["topic"] == "can" and c["text"] == sa.can_do(f)
    with pytest.raises(sa.SelfAwareError):
        sa.whoami_tool_result(f, "other")
