"""cgroups llm: без жёсткой квоты CPU по умолчанию, memory.high — RAM за вычетом резерва сеанса."""
from aios import perf_desktop


def test_llm_no_cpu_cap_and_memory_high_12g():
    plan = perf_desktop.cgroup_plan(4, 11964)
    assert plan["llm"]["cpu.max"] == "max 100000"
    assert int(plan["llm"]["memory.high"]) == (11964 - 1794) * perf_desktop.MB
    assert plan["session"]["cpu.weight"] == "400" and plan["llm"]["cpu.weight"] == "50"


def test_llm_cpu_cap_optional_and_small_ram():
    assert perf_desktop.cgroup_plan(4, 8000, llm_cpu_cap=True)["llm"]["cpu.max"] == "300000 100000"
    # мало RAM: не ниже прежних 60 %
    assert int(perf_desktop.cgroup_plan(2, 2048)["llm"]["memory.high"]) == int(2048 * 0.6) * perf_desktop.MB
