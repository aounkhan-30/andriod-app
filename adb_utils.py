"""Talks to an Android phone over ADB and returns clean data for PhoneScope."""
import os, re, shutil, subprocess, datetime

ADB = os.environ.get("ADB_PATH") or shutil.which("adb") or "adb"


class AdbError(Exception):
    pass


def _run(args, serial=None, timeout=12):
    cmd = [ADB] + (["-s", serial] if serial else []) + args
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise AdbError("ADB is not installed or not on PATH. Install Android platform-tools first.")
    except subprocess.TimeoutExpired:
        raise AdbError("The phone did not respond. Unplug, replug and try again.")
    return (out.stdout or "").strip()


def _sh(cmd, serial):
    return _run(["shell", cmd], serial)


def list_devices():
    out = _run(["devices"])
    devs = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            devs.append((parts[0], parts[1]))
    return devs


def luhn_valid(imei):
    if not re.fullmatch(r"\d{15}", imei or ""):
        return False
    total = 0
    for i, ch in enumerate(reversed(imei)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _imei(serial):
    # 1) properties some phones expose
    for prop in ("ro.ril.oem.imei", "persist.radio.imei", "ril.gsm.imei"):
        v = re.sub(r"\D", "", _sh(f"getprop {prop}", serial))
        if len(v) >= 15:
            return v[:15]
    # 2) service call (works on older Android; newer versions block it)
    raw = _sh("service call iphonesubinfo 1", serial)
    chars = "".join(re.findall(r"'([^']*)'", raw))
    digits = re.sub(r"\D", "", chars)
    return digits[:15] if len(digits) >= 15 else ""


def _first_int(serial, paths):
    for p in paths:
        v = _sh(f"cat {p} 2>/dev/null", serial).strip()
        if re.fullmatch(r"-?\d+", v):
            return int(v)
    return None


def _round_up(value, options):
    for o in options:
        if value <= o * 1.08:
            return o
    return options[-1]


API_YEAR = {28: 2018, 29: 2019, 30: 2020, 31: 2021, 32: 2022, 33: 2022, 34: 2023, 35: 2024, 36: 2025}


def _battery(serial):
    info = {}
    for line in _sh("dumpsys battery", serial).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            info[k.strip().lower()] = v.strip()
    status_map = {"1": "Unknown", "2": "Charging", "3": "Discharging", "4": "Not charging", "5": "Full"}
    health_map = {"2": "Good", "3": "Overheating", "4": "Dead", "5": "Over voltage", "6": "Failure", "7": "Cold"}
    level = int(info.get("level", "0") or 0)
    temp = int(info.get("temperature", "0") or 0) / 10
    base = ["/sys/class/power_supply/battery/", "/sys/class/power_supply/bms/"]
    cycles = _first_int(serial, [b + "cycle_count" for b in base])
    full = _first_int(serial, [b + "charge_full" for b in base])
    design = _first_int(serial, [b + "charge_full_design" for b in base])

    health_pct, src = None, "unavailable"
    if full and design and design > 0 and 0.4 < full / design <= 1.15:
        health_pct, src = min(100, round(full / design * 100)), "measured"
    elif cycles is not None:
        health_pct, src = max(60, round(100 - cycles * 0.035)), "estimated from cycles"
    return {
        "battery_level": level,
        "battery_temp": round(temp, 1),
        "battery_status": status_map.get(info.get("status", ""), "Unknown"),
        "battery_condition": health_map.get(info.get("health", ""), "Unknown"),
        "battery_health_pct": health_pct,
        "battery_health_src": src,
        "cycle_count": cycles,
    }


def collect(serial):
    prop = lambda p: _sh(f"getprop {p}", serial).strip()
    brand = prop("ro.product.brand") or prop("ro.product.manufacturer")
    model = prop("ro.product.marketname") or prop("ro.product.model")
    mem_kb = int(re.search(r"MemTotal:\s+(\d+)", _sh("cat /proc/meminfo", serial)).group(1))
    ram = _round_up(mem_kb / 1024 / 1024, [2, 3, 4, 6, 8, 12, 16, 24])
    df = _sh("df /data | tail -1", serial).split()
    storage = _round_up(int(df[1]) / 1024 / 1024, [16, 32, 64, 128, 256, 512, 1024]) if len(df) > 1 else 0
    api = int(re.sub(r"\D", "", prop("ro.product.first_api_level") or prop("ro.build.version.sdk") or "0") or 0)
    year = API_YEAR.get(api, datetime.date.today().year - 3)
    imei = _imei(serial)
    data = {
        "serial": serial, "brand": brand.title(), "model": model,
        "android": prop("ro.build.version.release"),
        "ram_gb": ram, "storage_gb": storage,
        "age_years": max(0, datetime.date.today().year - year),
        "imei": imei, "imei_valid": 1 if luhn_valid(imei) else 0,
        "screen": _sh("wm size", serial).replace("Physical size:", "").strip(),
    }
    data.update(_battery(serial))
    return data


def demo_device():
    return {
        "serial": "DEMO-0001", "brand": "Samsung", "model": "Galaxy A52 (demo)", "android": "13",
        "ram_gb": 8, "storage_gb": 128, "age_years": 5, "imei": "356938035643809", "imei_valid": 1,
        "screen": "1080x2400", "battery_level": 64, "battery_temp": 31.2, "battery_status": "Discharging",
        "battery_condition": "Good", "battery_health_pct": 81, "battery_health_src": "measured", "cycle_count": 612,
    }
