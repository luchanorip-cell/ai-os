import re

import pytest

from aios import install_disk as d

GIB = 1024 ** 3
MIB = 1024 ** 2
CYR = re.compile("[А-Яа-яЁё]")
NEXT = 48410988384
SMALL = 5027783488


def lsblk():
    return {"blockdevices": [
        {"name": "sda", "path": "/dev/sda", "size": str(500 * GIB), "type": "disk", "rm": False, "ro": False, "rota": "0",
         "mountpoints": [None], "model": "Samsung SSD", "tran": "sata", "children": [
             {"name": "sda1", "path": "/dev/sda1", "size": 512 * MIB, "type": "part", "rm": False, "ro": False, "rota": False, "mountpoints": ["/boot/efi"]}]},
        {"name": "nvme0n1", "path": "/dev/nvme0n1", "size": 1000 * GIB, "type": "disk", "rm": "0", "ro": "0", "rota": 0,
         "mountpoints": [None], "model": None, "tran": "nvme", "children": [
             {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "size": 10, "type": "part", "mountpoints": [None]}]},
        {"name": "sdb", "path": "/dev/sdb", "size": 16 * GIB, "type": "disk", "rm": True, "ro": 0, "rota": True,
         "mountpoints": [None], "model": "USB Stick", "tran": "usb", "children": [
             {"name": "sdb1", "path": "/dev/sdb1", "size": 16 * GIB, "type": "part", "mountpoints": ["/run/aios/iso"]}]},
        {"name": "loop0", "path": "/dev/loop0", "size": 1, "type": "loop", "mountpoints": [None]},
        {"name": "sr0", "path": "/dev/sr0", "size": 1, "type": "rom", "mountpoints": [None]},
        {"name": "sdc", "path": "/dev/sdc", "size": 64 * GIB, "type": "disk", "rm": False, "ro": True, "rota": False, "mountpoints": [None]},
    ]}


def test_constants():
    assert (d.ESP_MIB, d.ROOT_MIN_BYTES, d.RESERVE_BYTES) == (512, 16 * GIB, 8 * GIB)
    assert d.SUBVOLUMES == ["@", "@snapshots", "@models"]
    assert (d.ESP_TYPE, d.LINUX_TYPE) == ("EF00", "8300")


def test_parse_lsblk():
    r = d.parse_lsblk(lsblk())
    assert [x["path"] for x in r] == ["/dev/nvme0n1", "/dev/sda", "/dev/sdb"]
    by = {x["path"]: x for x in r}
    assert by["/dev/sda"]["size_bytes"] == 500 * GIB and by["/dev/sda"]["in_use"] is True
    assert by["/dev/sda"]["model"] == "Samsung SSD" and by["/dev/sda"]["rotational"] is False
    n = by["/dev/nvme0n1"]
    assert n["in_use"] is False and n["model"] == "" and n["transport"] == "nvme" and not n["is_installer_media"]
    u = by["/dev/sdb"]
    assert u["removable"] is True and u["rotational"] is True and u["is_installer_media"] is True and u["in_use"] is True
    assert set(n) >= {"path", "name", "size_bytes", "model", "removable", "readonly", "rotational", "transport", "in_use", "is_installer_media"}
    with pytest.raises(d.DiskError):
        d.parse_lsblk({"blockdevices": "x"})
    assert d.parse_lsblk({"blockdevices": []}) == []


def test_min_and_layout():
    assert d.min_disk_bytes(NEXT) == 512 * MIB + 16 * GIB + NEXT + 8 * GIB + 2 * MIB
    with pytest.raises(d.DiskError):
        d.min_disk_bytes(-1)
    size = 120 * GIB
    lay = d.plan_layout(size, model_bytes=NEXT)
    esp, data = lay["partitions"]
    assert esp == dict(number=1, name="ESP", start_mib=1, size_mib=512, fs="vfat", type="EF00")
    assert data["number"] == 2 and data["name"] == "aios-data" and data["fs"] == "btrfs" and data["type"] == "8300"
    assert data["start_mib"] == 513 and data["size_mib"] == size // MIB - 513 - 1
    assert lay["data_bytes"] == data["size_mib"] * MIB
    assert lay["free_after_models_bytes"] == lay["data_bytes"] - 16 * GIB - NEXT
    assert lay["subvolumes"] == ["@", "@snapshots", "@models"] and lay["subvolumes"] is not d.SUBVOLUMES


def test_layout_boundary_and_error():
    need = d.min_disk_bytes(SMALL)
    lay = d.plan_layout(need, model_bytes=SMALL)
    assert lay["free_after_models_bytes"] >= 0
    with pytest.raises(d.DiskError) as e:
        d.plan_layout(need - 1, model_bytes=SMALL)
    assert CYR.search(str(e.value)) and re.search(r"\d+\.\d", str(e.value))
    with pytest.raises(d.DiskError):
        d.plan_layout(20 * GIB, model_bytes=NEXT)


def test_device_and_parts():
    for ok in ("/dev/sda", "/dev/vdb", "/dev/nvme0n1", "/dev/mmcblk0", "/dev/xvda"):
        assert d.validate_device(ok) == ok
    for bad in ("/dev/sda1", "/dev/nvme0n1p1", "sda", "/dev/null", "/dev/mmcblk0p1", "/dev/sda; rm -rf /", "", "/dev/loop0"):
        with pytest.raises(d.DiskError):
            d.validate_device(bad)
    assert d.part_path("/dev/sda", 2) == "/dev/sda2"
    assert d.part_path("/dev/nvme0n1", 2) == "/dev/nvme0n1p2"
    assert d.part_path("/dev/mmcblk0", 1) == "/dev/mmcblk0p1"
    for n in (0, 129):
        with pytest.raises(d.DiskError):
            d.part_path("/dev/sda", n)
    with pytest.raises(d.DiskError):
        d.part_path("/dev/sda1", 1)


def test_partition_commands():
    lay = d.plan_layout(120 * GIB, model_bytes=NEXT)
    c = d.plan_partition_commands("/dev/nvme0n1", lay)
    assert c[0] == ["wipefs", "-a", "/dev/nvme0n1"] and c[1] == ["sgdisk", "--zap-all", "/dev/nvme0n1"]
    assert c[2] == ["sgdisk", "-n", "1:1MiB:+512MiB", "-t", "1:EF00", "-c", "1:ESP", "/dev/nvme0n1"]
    s = lay["partitions"][1]["size_mib"]
    assert c[3] == ["sgdisk", "-n", f"2:513MiB:+{s}MiB", "-t", "2:8300", "-c", "2:aios-data", "/dev/nvme0n1"]
    assert c[-2:] == [["partprobe", "/dev/nvme0n1"], ["udevadm", "settle"]]
    with pytest.raises(d.DiskError):
        d.plan_partition_commands("/dev/sda1", lay)


def test_mount_opts():
    assert d.btrfs_mount_opts(False) == "noatime,compress=zstd:1,space_cache=v2,ssd,discard=async"
    assert d.btrfs_mount_opts(True) == "noatime,compress=zstd:1,space_cache=v2,autodefrag"


def test_format_and_mount():
    c = d.plan_format_and_mount("/dev/sda")
    opts = d.btrfs_mount_opts(False)
    exp = [
        ["mkfs.vfat", "-F", "32", "-n", "AIOS-ESP", "/dev/sda1"],
        ["mkfs.btrfs", "-f", "-L", "aios-data", "/dev/sda2"],
        ["mkdir", "-p", "/aios-top"],
        ["mount", "/dev/sda2", "/aios-top"],
        ["btrfs", "subvolume", "create", "/aios-top/@"],
        ["btrfs", "subvolume", "create", "/aios-top/@snapshots"],
        ["btrfs", "subvolume", "create", "/aios-top/@models"],
        ["umount", "/aios-top"],
        ["mount", "-o", f"subvol=@,{opts}", "/dev/sda2", "/mnt/target"],
        ["mkdir", "-p", "/mnt/target/.snapshots", "/mnt/target/models", "/mnt/target/boot/efi"],
        ["mount", "-o", f"subvol=@snapshots,{opts}", "/dev/sda2", "/mnt/target/.snapshots"],
        ["mount", "-o", f"subvol=@models,{opts}", "/dev/sda2", "/mnt/target/models"],
        ["btrfs", "property", "set", "/mnt/target/models", "compression", "none"],
        ["mount", "/dev/sda1", "/mnt/target/boot/efi"],
    ]
    assert c == exp
    c2 = d.plan_format_and_mount("/dev/nvme0n1", target="/t", rotational=True)
    assert ["mkfs.btrfs", "-f", "-L", "aios-data", "/dev/nvme0n1p2"] in c2
    assert any("autodefrag" in " ".join(x) for x in c2)
    for x in c + c2:
        if x[0].startswith("mkfs"):
            assert x[-1].startswith("/dev/sda") or x[-1].startswith("/dev/nvme0n1")
    for t in ("/", "rel"):
        with pytest.raises(d.DiskError):
            d.plan_format_and_mount("/dev/sda", target=t)


def test_fstab():
    t = d.render_fstab(esp_uuid="ABCD-1234", data_uuid="11111111-2222-3333-4444-555555555555")
    assert t.endswith("\n")
    rows = [l.split() for l in t.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    opts = d.btrfs_mount_opts(False)
    du = "UUID=11111111-2222-3333-4444-555555555555"
    assert rows == [
        [du, "/", "btrfs", f"subvol=@,{opts}", "0", "0"],
        [du, "/.snapshots", "btrfs", f"subvol=@snapshots,{opts}", "0", "0"],
        [du, "/models", "btrfs", f"subvol=@models,{opts}", "0", "0"],
        ["UUID=ABCD-1234", "/boot/efi", "vfat", "umask=0077,shortname=winnt", "0", "2"],
    ]
    t2 = d.render_fstab(esp_uuid="ABCD-1234", data_uuid="11111111-2222-3333-4444-555555555555", rotational=True)
    assert "autodefrag" in t2
    for u in ("", "zz", "not a uuid", "abc;rm"):
        with pytest.raises(d.DiskError):
            d.render_fstab(esp_uuid=u, data_uuid="11111111-2222-3333-4444-555555555555")


def test_bootloader():
    c = d.plan_bootloader(device="/dev/sda")
    assert c[0] == ["mkdir", "-p", "/mnt/target/boot/efi/EFI/BOOT", "/mnt/target/boot/efi/EFI/aios"]
    assert ["cp", "/mnt/target/aios/payload/BOOTX64.EFI", "/mnt/target/boot/efi/EFI/BOOT/BOOTX64.EFI"] in c
    assert ["cp", "/mnt/target/aios/payload/BOOTX64.EFI", "/mnt/target/boot/efi/EFI/aios/aios.efi"] in c
    assert ["efibootmgr", "--create", "--disk", "/dev/sda", "--part", "1", "--label", "AI-OS", "--loader", "\\EFI\\aios\\aios.efi"] in c
    assert c[-1] == ["sync"]
    with pytest.raises(d.DiskError):
        d.plan_bootloader(device="/dev/sda1")


def test_erase_confirmation():
    assert d.erase_phrase("/dev/sda") == "СТЕРЕТЬ /dev/sda"
    assert d.check_erase_confirmation("/dev/sda", "СТЕРЕТЬ /dev/sda")
    assert d.check_erase_confirmation("/dev/sda", "  СТЕРЕТЬ /dev/sda \n")
    assert not d.check_erase_confirmation("/dev/sda", "стереть /dev/sda")
    assert not d.check_erase_confirmation("/dev/sda", "СТЕРЕТЬ /dev/sdb")
    assert not d.check_erase_confirmation("/dev/sda", "")
    with pytest.raises(d.DiskError):
        d.erase_phrase("/dev/sda1")
