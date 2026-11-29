import json
import re

import pytest

from aios import install_config as ic

CYR = re.compile("[А-Яа-яЁё]")
V1 = "$6$saltstring$svn8UoSVapNtMuq1ukKS4tPQd8iKwSMHWjl/O817G3uBnIFNjnQJuesI68u4OTLiBFdcbYEdFCoEOfaS35inz1"
V2 = "$6$rounds=10000$saltstringsaltst$OW1/O6BYHV6BcXZu8QVeXbDWra3Oeqh0sbHbbMCVNSnCM/UrjmM0Dp8vOuZeHBy/YTBmSK6H9qs/y3RnOaw5v."
V3 = "$6$abcdefgh$wF3vRcA.3z5zIFrdpDH7RoLkd0jqnghVSE0NrxUey.TI4ASQbzlO7u5BPU2wGsRITHKIsQ/3mfbdtYf/x8yEg/"


def answers(**o):
    a = dict(language="ru_RU.UTF-8", keyboard={"layouts": ["us", "ru"], "switch": "alt_shift"}, timezone="Europe/Moscow",
             hostname="aios-pc", username="anton", fullname="Антон", password="Str0ng-pass!", password_confirm="Str0ng-pass!",
             network={"mode": "dhcp"}, model="auto")
    a.update(o)
    return a


def test_crypt_vectors():
    assert ic.sha512_crypt("Hello world!", "saltstring") == V1
    assert ic.sha512_crypt("Hello world!", "saltstringsaltst", rounds=10000) == V2
    assert ic.sha512_crypt("пароль", "abcdefgh") == V3
    assert ic.sha512_crypt("пароль", "abcdefgh", rounds=5000) == V3


@pytest.mark.parametrize("args", [("p", ""), ("p", "x" * 17), ("p", "bad salt"), ("p", "a$b")])
def test_crypt_bad_salt(args):
    with pytest.raises(ic.InstallConfigError):
        ic.sha512_crypt(*args)


@pytest.mark.parametrize("r", [999, 1000000000])
def test_crypt_bad_rounds(r):
    with pytest.raises(ic.InstallConfigError):
        ic.sha512_crypt("p", "salt", rounds=r)


def test_salt():
    s = ic.generate_salt()
    assert len(s) == 16 and re.fullmatch("[./0-9A-Za-z]{16}", s)
    assert len({ic.generate_salt() for _ in range(20)}) > 1


def test_locale_host_user():
    assert ic.validate_locale("ru_RU.UTF-8") == "ru_RU.UTF-8"
    for bad in ("fr_FR.UTF-8", "", "ru_RU"):
        with pytest.raises(ic.InstallConfigError):
            ic.validate_locale(bad)
    for ok in ("a", "aios-pc", "x" * 63, "pc1"):
        assert ic.validate_hostname(ok) == ok
    for bad in ("", "-a", "a-", "A", "a_b", "x" * 64, "a b", "пк"):
        with pytest.raises(ic.InstallConfigError):
            ic.validate_hostname(bad)
    for ok in ("anton", "_x", "a-b_c9", "u" * 32):
        assert ic.validate_username(ok) == ok
    for bad in ("", "Root", "root", "aiosd", "wheel", "1a", "a b", "u" * 33, "-a"):
        with pytest.raises(ic.InstallConfigError):
            ic.validate_username(bad)


def test_timezone():
    for ok in ("Europe/Moscow", "UTC", "America/Argentina/Buenos_Aires", "Etc/GMT+3"):
        assert ic.validate_timezone(ok) == ok
    for bad in ("", "Moscow", "../etc/passwd", "Europe/../x", "europe moscow", "Europe/"):
        with pytest.raises(ic.InstallConfigError):
            ic.validate_timezone(bad)
    assert ic.validate_timezone("Europe/Moscow", {"Europe/Moscow"}) == "Europe/Moscow"
    with pytest.raises(ic.InstallConfigError):
        ic.validate_timezone("Europe/Paris", {"Europe/Moscow"})


def test_network_ok():
    assert ic.validate_network({"mode": "dhcp", "x": 1}) == {"mode": "dhcp"}
    assert ic.validate_network({"mode": "offline"}) == {"mode": "offline"}
    n = ic.validate_network({"mode": "static", "address": "192.168.1.10/24", "gateway": "192.168.1.1", "dns": ["1.1.1.1", "8.8.8.8"]})
    assert n == {"mode": "static", "address": "192.168.1.10/24", "gateway": "192.168.1.1", "dns": ["1.1.1.1", "8.8.8.8"]}
    n6 = ic.validate_network({"mode": "static", "address": "fd00::10/64", "gateway": "fd00::1", "dns": ["fd00::1"]})
    assert n6["address"] == "fd00::10/64"


@pytest.mark.parametrize("bad", [
    {"mode": "wifi"},
    {"mode": "static"},
    {"mode": "static", "address": "192.168.1.10", "gateway": "192.168.1.1", "dns": ["1.1.1.1"]},
    {"mode": "static", "address": "192.168.1.10/32", "gateway": "192.168.1.1", "dns": ["1.1.1.1"]},
    {"mode": "static", "address": "192.168.1.0/24", "gateway": "192.168.1.1", "dns": ["1.1.1.1"]},
    {"mode": "static", "address": "192.168.1.10/24", "gateway": "10.0.0.1", "dns": ["1.1.1.1"]},
    {"mode": "static", "address": "192.168.1.10/24", "gateway": "192.168.1.10", "dns": ["1.1.1.1"]},
    {"mode": "static", "address": "192.168.1.10/24", "gateway": "fd00::1", "dns": ["1.1.1.1"]},
    {"mode": "static", "address": "192.168.1.10/24", "gateway": "192.168.1.1", "dns": []},
    {"mode": "static", "address": "192.168.1.10/24", "gateway": "192.168.1.1", "dns": ["1.1.1.1", "8.8.8.8", "9.9.9.9", "1.0.0.1"]},
    {"mode": "static", "address": "192.168.1.10/24", "gateway": "192.168.1.1", "dns": ["not-an-ip"]},
])
def test_network_bad(bad):
    with pytest.raises(ic.InstallConfigError):
        ic.validate_network(bad)


def test_password_check():
    r = ic.password_check("Str0ng-pass!", "anton")
    assert r["ok"] and r["problems"] == [] and r["score"] >= 3
    assert ic.password_check("Aa1!Aa1!Aa1!x")["score"] == 4
    for pw, user in (("short1A", ""), ("password", ""), ("PASSWORD1", "x"), ("anton1234", "anton"), ("xxANTONxx1", "anton"),
                     ("alllowercase", ""), ("12345678", ""), ("a" * 129 + "1", ""), ("bad\npass1A", ""), ("Anton", "anton")):
        r = ic.password_check(pw, user)
        assert not r["ok"] and r["problems"] and all(CYR.search(p) for p in r["problems"]), pw
    assert ic.password_check("abcdefg1", "")["ok"]
    assert ic.password_check("пароль-Пароль1", "")["ok"]
    assert ic.password_check("Ab1", "")["score"] <= 4


def test_build_config_ok():
    cfg = ic.build_config(answers(), salt="saltstring")
    assert set(cfg) == {"language", "keyboard", "timezone", "hostname", "username", "fullname", "password_hash", "network", "model"}
    assert cfg["password_hash"] == ic.sha512_crypt("Str0ng-pass!", "saltstring")
    assert cfg["keyboard"] == {"layouts": ["us", "ru"], "switch": "alt_shift"}
    assert "password" not in cfg and "password_confirm" not in cfg
    cfg2 = ic.build_config(answers(fullname=None) if False else {k: v for k, v in answers().items() if k != "fullname"}, salt="s")
    assert cfg2["fullname"] == ""
    cfg3 = ic.build_config(answers(), known_timezones={"Europe/Moscow"})
    assert cfg3["password_hash"].startswith("$6$")


def test_build_config_errors_accumulate():
    bad = answers(language="xx", hostname="BAD", password="weak", password_confirm="other", model="gpt", username="root",
                  keyboard={"layouts": ["us", "us"], "switch": "alt_shift"}, network={"mode": "static"})
    with pytest.raises(ic.InstallConfigError) as e:
        ic.build_config(bad)
    errs = e.value.errors
    for k in ("language", "hostname", "password", "password_confirm", "model", "username", "keyboard", "network"):
        assert k in errs and CYR.search(errs[k]), k
    assert "timezone" not in errs
    with pytest.raises(ic.InstallConfigError) as e:
        ic.build_config(answers(password_confirm="Different1!"))
    assert set(e.value.errors) == {"password_confirm"}
    with pytest.raises(ic.InstallConfigError) as e:
        ic.build_config(answers(keyboard={"layouts": ["de"], "switch": "alt_shift"}))
    assert "keyboard" in e.value.errors
    with pytest.raises(ic.InstallConfigError) as e:
        ic.build_config(answers(keyboard={"layouts": ["us"], "switch": "caps"}))
    assert "keyboard" in e.value.errors
    with pytest.raises(ic.InstallConfigError) as e:
        ic.build_config(answers(fullname="a:b"))
    assert "fullname" in e.value.errors
    with pytest.raises(ic.InstallConfigError) as e:
        ic.build_config(answers(timezone="Europe/Paris"), known_timezones={"Europe/Moscow"})
    assert "timezone" in e.value.errors


def test_redact_and_serialize():
    cfg = ic.build_config(answers(), salt="saltstring")
    red = ic.redacted_config(cfg)
    assert red["password_hash"] == "***" and cfg["password_hash"] != "***"
    assert red["keyboard"] is not cfg["keyboard"]
    assert V1 not in json.dumps(red)
    s = ic.serialize_config(cfg)
    assert json.loads(s) == cfg and "Антон" in s and s.index('"fullname"') < s.index('"hostname"')


def test_target_files():
    cfg = ic.build_config(answers(), salt="saltstring")
    f = ic.render_target_files(cfg)
    assert f == {"etc/hostname": "aios-pc\n", "etc/hosts": "127.0.0.1 localhost\n127.0.1.1 aios-pc\n::1 localhost\n",
                 "etc/locale.conf": "LANG=ru_RU.UTF-8\n", "etc/timezone": "Europe/Moscow\n"}
    assert "Str0ng" not in "".join(f.values()) and cfg["password_hash"] not in "".join(f.values())


def test_account_steps():
    cfg = ic.build_config(answers(), salt="saltstring")
    st = ic.plan_account_steps(cfg, target="/mnt/target")
    assert [s["argv"][:3] for s in st][0] == ["ln", "-sf", "/usr/share/zoneinfo/Europe/Moscow"]
    assert st[0]["argv"][3] == "/mnt/target/etc/localtime"
    assert st[1]["argv"] == ["chroot", "/mnt/target", "useradd", "-m", "-s", "/bin/sh", "-G", "wheel", "-c", "Антон", "anton"]
    assert st[2]["argv"] == ["chroot", "/mnt/target", "chpasswd", "-e"]
    assert st[2]["stdin"] == f"anton:{cfg['password_hash']}\n"
    assert st[3]["argv"] == ["chroot", "/mnt/target", "passwd", "-l", "root"]
    assert [s["stdin"] for s in st] == [None, None, st[2]["stdin"], None]
    flat = " ".join(" ".join(s["argv"]) for s in st)
    assert cfg["password_hash"] not in flat and "Str0ng" not in flat
    cfg["fullname"] = ""
    st2 = ic.plan_account_steps(cfg, target="/mnt/target")
    assert st2[1]["argv"] == ["chroot", "/mnt/target", "useradd", "-m", "-s", "/bin/sh", "-G", "wheel", "anton"]
    for t in ("/", "relative", ""):
        with pytest.raises(ic.InstallConfigError):
            ic.plan_account_steps(cfg, target=t)
