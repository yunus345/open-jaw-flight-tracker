"""Günlük taramayı işletim sisteminin zamanlayıcısına ekler, durumunu gösterir veya kaldırır.

Kullanım:
  python zamanla.py            # kur (saat: config.yaml -> schedule_time, varsayılan 09:00)
  python zamanla.py --durum    # kurulu mu, son çalışma
  python zamanla.py --kaldir   # kaldır
  python zamanla.py --goster   # kurmadan, oluşturulacak dosyayı / komutu göster

macOS:   launchd (~/Library/LaunchAgents/local.ucakbileti.tarama.plist). Mac o saatte uykudaysa
         uyanınca bir kez çalışır; kapalıysa o gün atlanır. Çıktı: logs/launchd.log
Windows: Görev Zamanlayıcı ("UcakBileti\\Tarama"). Bilgisayar o saatte kapalıysa açılınca çalışır.
         Sadece oturum açıkken çalışır (bildirim gösterebilmek için). Çıktı: logs\\gorev.log
Linux:   crontab satırı yazdırılır; kendin eklersin (crontab -e).

Tarama günde bir kez korumalıdır: aynı gün ikinci kez çalışırsa hiçbir şey yapmadan çıkar.
"""

import argparse
import os
import platform
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

import config

ROOT = Path(__file__).resolve().parent
LABEL = "local.ucakbileti.tarama"
TASK = "UcakBileti\\Tarama"


def venv_python():
    win = ROOT / ".venv" / "Scripts" / "python.exe"
    unix = ROOT / ".venv" / "bin" / "python"
    for p in (win, unix):
        if p.exists():
            return p
    sys.exit("Sanal ortam (.venv) bulunamadı. Önce kurulum: sh kurulum.sh (Windows: kurulum.bat)")


def schedule_time():
    try:
        cfg = config.load(ROOT / "config.yaml")
    except config.ConfigError as e:
        sys.exit(f"config.yaml hatası:\n{e}")
    hour, minute = map(int, cfg["schedule_time"].split(":"))
    return hour, minute


def run(cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit(f"Komut başarısız ({' '.join(cmd)}):\n{r.stderr.strip() or r.stdout.strip()}")
    return r


# ── macOS: launchd ──

def mac_plist_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def mac_plist(hour, minute):
    log = str(ROOT / "logs" / "launchd.log")
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [str(venv_python()), str(ROOT / "main.py")],
        "WorkingDirectory": str(ROOT),
        "StartCalendarInterval": {"Hour": hour, "Minute": minute},
        "EnvironmentVariables": {"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
        "StandardOutPath": log,
        "StandardErrorPath": log,
    })


def mac(action, hour, minute):
    domain = f"gui/{os.getuid()}"
    path = mac_plist_path()
    if action == "goster":
        print(f"# {path}\n{mac_plist(hour, minute).decode()}")
    elif action == "kur":
        (ROOT / "logs").mkdir(exist_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=False)  # eski sürüm yüklüyse
        path.write_bytes(mac_plist(hour, minute))
        run(["launchctl", "bootstrap", domain, str(path)])
        print(f"Kuruldu: her gün {hour:02d}:{minute:02d} ({path})")
        print("Kontrol:  python zamanla.py --durum   ·   çıktı: logs/launchd.log")
        print("Kaldır:   python zamanla.py --kaldir")
    elif action == "durum":
        r = run(["launchctl", "print", f"{domain}/{LABEL}"], check=False)
        if r.returncode != 0:
            print("Kurulu değil.")
            return
        keep = ("state =", "runs =", "last exit code", "path =")
        lines = [line.strip() for line in r.stdout.splitlines() if line.strip().startswith(keep)]
        print("\n".join(dict.fromkeys(lines)))
    elif action == "kaldir":
        run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=False)
        if path.exists():
            path.unlink()
        print("Kaldırıldı.")


# ── Windows: Görev Zamanlayıcı ──

def win_xml(hour, minute):
    py = venv_python()
    # PYTHONUTF8: çıktı dosyaya giderken Türkçe karakter / simge hatası olmasın
    args = f'/c set PYTHONUTF8=1&& "{py}" main.py >> logs\\gorev.log 2>&1'
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Uçuş fiyat takibi: günlük tarama (zamanla.py ile oluşturuldu)</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>2000-01-01T{hour:02d}:{minute:02d}:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>cmd.exe</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(str(ROOT))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def windows(action, hour, minute):
    if action == "goster":
        print(win_xml(hour, minute))
    elif action == "kur":
        (ROOT / "logs").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory() as d:
            xml = Path(d) / "gorev.xml"
            xml.write_text(win_xml(hour, minute), encoding="utf-16")
            run(["schtasks", "/Create", "/TN", TASK, "/XML", str(xml), "/F"])
        print(f"Kuruldu: her gün {hour:02d}:{minute:02d} (Görev Zamanlayıcı: {TASK})")
        print("Kontrol:  python zamanla.py --durum   ·   çıktı: logs\\gorev.log")
        print("Kaldır:   python zamanla.py --kaldir")
    elif action == "durum":
        r = run(["schtasks", "/Query", "/TN", TASK, "/V", "/FO", "LIST"], check=False)
        print(r.stdout.strip() if r.returncode == 0 else "Kurulu değil.")
    elif action == "kaldir":
        r = run(["schtasks", "/Delete", "/TN", TASK, "/F"], check=False)
        print("Kaldırıldı." if r.returncode == 0 else "Kurulu değil.")


# ── Linux ve diğerleri: cron satırı ──

def cron_line(hour, minute):
    return f"{minute} {hour} * * * cd '{ROOT}' && .venv/bin/python main.py >> logs/cron.log 2>&1"


def other(action, hour, minute):
    if action == "kaldir":
        print("crontab -e ile açıp main.py satırını sil.")
        return
    print("Bu sistemde otomatik kurulum yok. `crontab -e` ile açıp şu satırı ekle:\n")
    print("  " + cron_line(hour, minute))
    print("\nNot: cron, bilgisayar o saatte kapalıysa taramayı atlar; masaüstü bildirimi de "
          "genelde görünmez (sonuç logs/cron.log ve output/latest_ozet.md'de).")
    (ROOT / "logs").mkdir(exist_ok=True)


def main():
    ap = argparse.ArgumentParser(description="Günlük taramayı zamanlayıcıya ekle / kaldır.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--durum", action="store_true", help="kurulu mu, son çalışma")
    g.add_argument("--kaldir", action="store_true", help="kaldır")
    g.add_argument("--goster", action="store_true", help="kurmadan, oluşturulacak dosyayı göster")
    args = ap.parse_args()
    action = "durum" if args.durum else "kaldir" if args.kaldir else "goster" if args.goster else "kur"
    hour, minute = schedule_time() if action in ("kur", "goster") else (0, 0)

    system = platform.system()
    if system == "Darwin":
        mac(action, hour, minute)
    elif system == "Windows":
        windows(action, hour, minute)
    else:
        other(action, hour, minute)


if __name__ == "__main__":
    main()
