#!/usr/bin/env python3
"""Read Linux CPU telemetry and apply auto-cpufreq overrides through Polkit."""

import argparse
import fcntl
import json
import os
import pickle
import re
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from statistics import mean

CPU = Path("/sys/devices/system/cpu")
CPUFREQ = CPU / "cpufreq"
STATE_DIR = Path("/opt/auto-cpufreq")
DAEMON_SERVICE = "auto-cpufreq.service"
CONFLICTING_SERVICES = ("power-profiles-daemon", "tuned", "tuned-ppd", "tlp")
PROFILE_TO_GOVERNOR = {
    "power-saver": "powersave",
    "balanced": "reset",
    "performance": "performance",
}
GOVERNOR_CHOICES = ("reset", "powersave", "performance")
TURBO_CHOICES = ("auto", "never", "always")
TOKEN = re.compile(r"[a-zA-Z0-9_-]{1,64}")


def read_text(path, limit=4096):
    try:
        with path.open(encoding="ascii") as stream:
            value = stream.read(limit + 1)
    except (OSError, UnicodeError):
        return None
    return value.strip() if len(value) <= limit else None


def read_number(path):
    value = read_text(path, 32)
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def trusted_executable(paths):
    for candidate in map(Path, paths):
        try:
            resolved = candidate.resolve(strict=True)
            info = resolved.stat()
            if (stat.S_ISREG(info.st_mode) and os.access(candidate, os.X_OK)
                    and all(path.stat().st_uid == 0 and path.stat().st_mode & 0o022 == 0
                            for path in (resolved, *resolved.parents, *candidate.parents))):
                return str(candidate)
        except (OSError, RuntimeError):
            continue
    return None


def run_command(args, timeout):
    try:
        return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=timeout, check=False,
                              text=True, encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None


def service_states():
    units = [DAEMON_SERVICE, *(service + ".service" for service in CONFLICTING_SERVICES)]
    args = ["/usr/bin/systemctl", "show", "--property=Id", "--property=ActiveState", *units]
    result = run_command(args, timeout=2)
    if result is None or result.returncode != 0:
        return False, []

    states = {}
    for section in result.stdout.strip().split("\n\n"):
        fields = dict(line.split("=", maxsplit=1) for line in section.splitlines() if "=" in line)
        states[fields.get("Id")] = fields.get("ActiveState")
    active = states.get(DAEMON_SERVICE) in {"active", "reloading"}
    conflicts = [service for service in CONFLICTING_SERVICES
                 if states.get(service + ".service") in {"active", "activating", "reloading"}]
    return active, conflicts


def runtime_directory():
    directory = Path(f"/run/user/{os.getuid()}")
    try:
        info = directory.stat()
    except OSError:
        return None
    if info.st_uid == os.getuid() and stat.S_ISDIR(info.st_mode) and info.st_mode & 0o077 == 0:
        return directory
    return None


def cli_capabilities(executable):
    if executable is None:
        return False, False
    runtime = runtime_directory()
    cache = runtime / "omarchy-power-control-capabilities.json" if runtime else None
    try:
        info = Path(executable).stat()
    except OSError:
        return False, False
    key = [executable, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]

    if cache is not None:
        try:
            cache_info = cache.lstat()
            cache_age = time.time() - cache_info.st_mtime
            if stat.S_ISREG(cache_info.st_mode) and 0 <= cache_age < 60:
                stored = json.loads(read_text(cache, 1024) or "{}")
                flags = stored.get("flags")
                if (stored.get("key") == key and isinstance(flags, list) and len(flags) == 2
                        and all(isinstance(flag, bool) for flag in flags)):
                    return tuple(flags)
        except (AttributeError, OSError, ValueError):
            pass

    result = run_command([executable, "--help"], timeout=4)
    if result is None or result.returncode != 0:
        return False, False
    lines = [line.strip() for line in result.stdout.splitlines()]
    flags = tuple(any(line.startswith(option + " ") for line in lines)
                  for option in ("--force", "--turbo"))

    if cache is not None:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=runtime,
                                             prefix=".power-control-", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump({"key": key, "flags": flags}, stream)
            temporary.replace(cache)
        except OSError:
            pass
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
    return flags


def authorize_label(command, reason):
    if not reason:
        return
    # The shell matches the helper and its arguments, without pkexec's own
    # options. The packaged auto-cpufreq policy may provide its own prompt.
    shell = "/usr/share/omarchy/bin/omarchy-shell"
    label = " ".join(reason.split())[:160]
    if label and label.isprintable():
        run_command([shell, "-q", "omarchy.polkit", "expect", " ".join(command), label], timeout=2)


def override_value(filename, choices, default):
    try:
        with (STATE_DIR / filename).open("rb") as stream:
            encoded = stream.read(129)
    except FileNotFoundError:
        return default
    except OSError:
        return None

    # Compare against the bytes auto-cpufreq writes for these strings.
    # Reading a setting must never deserialize executable pickle opcodes.
    for choice in choices:
        for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
            if encoded == pickle.dumps(choice, protocol=protocol):
                return choice
    return None


def policies():
    paths = sorted(CPUFREQ.glob("policy[0-9]*"))
    return paths or sorted(CPU.glob("cpu[0-9]*/cpufreq"))


def token_summary(values):
    tokens = {value for value in values if value is not None and TOKEN.fullmatch(value)}
    if len(tokens) > 1:
        return "mixed"
    return next(iter(tokens), None)


def cpu_governor_choices(paths):
    available = []
    for path in paths:
        values = read_text(path / "scaling_available_governors")
        if values:
            available.append(set(values.split()))
    if not available:
        return ["reset"]
    supported = set.intersection(*available)
    return [choice for choice in GOVERNOR_CHOICES if choice == "reset" or choice in supported]


def turbo_enabled():
    for path, on in ((CPU / "intel_pstate/no_turbo", 0), (CPUFREQ / "boost", 1)):
        value = read_number(path)
        if value in (0, 1):
            return value == on

    values = {read_number(path / "boost") for path in policies()} & {0, 1}
    return bool(values.pop()) if len(values) == 1 else None


def cpu_times():
    try:
        with Path("/proc/stat").open(encoding="ascii") as stream:
            fields = stream.readline(1024).split()
        if len(fields) < 6 or fields[0] != "cpu":
            return None
        # guest and guest_nice are already included in user and nice.
        times = list(map(int, fields[1:9]))
        return sum(times), times[3] + times[4]
    except (OSError, UnicodeError, ValueError):
        return None


def cpu_usage(before, after):
    if before is None or after is None:
        return None
    total = after[0] - before[0]
    idle = after[1] - before[1]
    return 100 * (total - idle) / total if 0 <= idle <= total and total > 0 else None


def cpu_temperatures():
    temperatures = []
    for device in sorted(Path("/sys/class/hwmon").glob("hwmon[0-9]*")):
        name = read_text(device / "name", 64)
        if name not in {"coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal"}:
            continue
        samples = []
        for sensor in device.glob("temp[0-9]*_input"):
            label = read_text(sensor.with_name(sensor.name.replace("_input", "_label")), 64)
            value = read_number(sensor)
            if value is not None and -20_000 <= value <= 150_000:
                samples.append((label or "", value / 1000))
        if name == "coretemp":
            preferred = [value for label, value in samples if label.startswith("Core ")]
        else:
            preferred = [value for label, value in samples if label == "Tdie"]
            if not preferred:
                preferred = [value for label, value in samples if label == "Tctl"]
        temperatures.extend(preferred or [value for _, value in samples])

    if not temperatures:
        for zone in Path("/sys/class/thermal").glob("thermal_zone[0-9]*"):
            kind = read_text(zone / "type", 64)
            if kind in {"x86_pkg_temp", "cpu_thermal", "cpu-thermal", "soc_thermal"}:
                value = read_number(zone / "temp")
                if value is not None and -20_000 <= value <= 150_000:
                    temperatures.append(value / 1000)
    return temperatures


def core_frequencies(paths):
    readings = []
    for policy in paths:
        for name in ("scaling_cur_freq", "cpuinfo_cur_freq", "cpuinfo_avg_freq"):
            value = read_number(policy / name)
            if value is not None and 0 < value <= 20_000_000:
                readings.append(value / 1000)
                break
    if not readings:
        try:
            with Path("/proc/cpuinfo").open(encoding="ascii") as stream:
                for line in stream:
                    key, _, value = line.partition(":")
                    if key.strip() == "cpu MHz":
                        number = float(value)
                        if 0 < number <= 20_000:
                            readings.append(number)
        except (OSError, UnicodeError, ValueError):
            pass
    return readings


def status():
    start = time.monotonic()
    before = cpu_times()
    governor_override = override_value("override.pickle", GOVERNOR_CHOICES[1:], "default")
    turbo_override = override_value("turbo-override.pickle", TURBO_CHOICES[1:], "auto")
    paths = policies()
    governor = token_summary(read_text(path / "scaling_governor", 64) for path in paths)
    epp = token_summary(read_text(path / "energy_performance_preference", 64) for path in paths)
    epb = token_summary(read_text(path / "power/energy_perf_bias", 64)
                        for path in CPU.glob("cpu[0-9]*"))
    boost = turbo_enabled()
    temperatures = cpu_temperatures()
    frequencies = core_frequencies(paths)
    load1, load5, load15 = os.getloadavg()
    executable = auto_cpufreq()
    installed = executable is not None
    active, conflicts = service_states()
    governor_supported, turbo_supported = cli_capabilities(executable)
    available = cpu_governor_choices(paths) if governor_supported else []
    time.sleep(max(0, 0.15 - (time.monotonic() - start)))

    return {
        "installed": installed,
        "daemonActive": installed and active,
        "conflictingServices": conflicts,
        "canAuthorize": policykit() is not None and runtime_directory() is not None,
        "governorSupported": governor_supported,
        "governorChoices": available,
        "governorOverride": governor_override if installed else None,
        "turboSupported": turbo_supported and boost is not None,
        "turboOverride": turbo_override if installed else None,
        "profile": {"default": "balanced", "powersave": "power-saver",
                    "performance": "performance"}.get(governor_override) if installed else None,
        "governor": governor,
        "epp": epp,
        "epb": epb,
        "turboEnabled": boost,
        "cpuUsage": cpu_usage(before, cpu_times()),
        "load1": load1,
        "load5": load5,
        "load15": load15,
        "cpuTemperature": mean(temperatures) if temperatures else None,
        "minCoreMhz": min(frequencies, default=None),
        "peakCoreMhz": max(frequencies, default=None),
    }


def auto_cpufreq():
    return trusted_executable(("/usr/bin/auto-cpufreq", "/usr/local/bin/auto-cpufreq"))


def policykit():
    return trusted_executable(("/usr/bin/pkexec",))


def apply_override(executable, pkexec, control, value, reason):
    active, conflicts = service_states()
    if not active:
        return "daemonInactive"
    if conflicts:
        return "conflictingServices"
    governor_supported, turbo_supported = cli_capabilities(executable)
    if control == "governor":
        if not governor_supported or value not in cpu_governor_choices(policies()):
            return "unsupported"
        option = "--force"
    else:
        if not turbo_supported or turbo_enabled() is None:
            return "unsupported"
        option = "--turbo"

    command = [executable, option, value]
    authorize_label(command, reason)
    result = run_command([pkexec, "--disable-internal-agent", *command], timeout=120)
    if result is None:
        return "commandFailed"
    if result.returncode == 126:
        return "authorizationCancelled"
    if result.returncode == 127:
        return "authorizationUnavailable"
    if result.returncode != 0:
        return "commandFailed"

    if control == "governor":
        actual = override_value("override.pickle", GOVERNOR_CHOICES[1:], "default")
        expected = "default" if value == "reset" else value
    else:
        actual = override_value("turbo-override.pickle", TURBO_CHOICES[1:], "auto")
        expected = value
    return None if actual == expected else "notApplied"


def set_override(control, value, reason):
    if control == "profile":
        control, value = "governor", PROFILE_TO_GOVERNOR.get(value)
    choices = {"governor": GOVERNOR_CHOICES, "turbo": TURBO_CHOICES}.get(control, ())
    if value not in choices:
        return "invalidChoice"
    executable = auto_cpufreq()
    if executable is None:
        return "notInstalled"
    pkexec = policykit()
    if pkexec is None:
        return "authorizationUnavailable"

    runtime = runtime_directory()
    if runtime is None:
        return "runtimeUnavailable"
    lock_path = runtime / "omarchy-power-control.lock"
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError:
        return "runtimeUnavailable"
    try:
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                return "runtimeUnavailable"
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return "busy"
        except OSError:
            return "runtimeUnavailable"
        return apply_override(executable, pkexec, control, value, reason)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    setter = commands.add_parser("set")
    setter.add_argument("control")
    setter.add_argument("value")
    setter.add_argument("--reason", default="Change CPU power settings")
    args = parser.parse_args()
    if args.command == "status":
        print(json.dumps(status(), allow_nan=False))
        return 0

    error = set_override(args.control, args.value, args.reason)
    print(json.dumps({"ok": error is None, "error": error}))
    return int(error is not None)


if __name__ == "__main__":
    raise SystemExit(main())
