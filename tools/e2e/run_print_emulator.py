"""'PDF로 저장·인쇄' in the Android app (7단계, PrintPlugin) on the emulator: the app's web page asks the Print plugin
and Android's print screen (print spooler, where 'PDF로 저장' or a printer is chosen) opens over the app. Nothing is
saved or printed by the test (it goes back).

Needs: emulator on, debug APK built for http://localhost:8012/app/next/, server venv.
  python tools/e2e/run_print_emulator.py
"""
import sys
import time

from common import CopyServer
from run_emulator import APK, PKG, PORT, adb, check, reset_app, results, wait, web


def top():
    out = adb("shell", "dumpsys", "activity", "activities")
    return next((l for l in out.splitlines() if "topResumedActivity" in l), "")


def main():
    if "emulator-" not in adb("devices"):
        raise SystemExit("에뮬레이터가 켜져 있지 않아요.")
    with CopyServer(PORT):
        adb("reverse", f"tcp:{PORT}", f"tcp:{PORT}")
        print("설치:", adb("install", "-r", str(APK)).strip()[-10:], flush=True)
        try:
            reset_app()
            adb("logcat", "-c")
            adb("shell", "am", "start", "-n", f"{PKG}/.MainActivity")
            check("앱 웹 화면이 열림", wait(lambda: (web("location.href") or "").startswith(f"http://localhost:{PORT}/"), 40, 2))
            check("Print 플러그인이 있음", web("!!(window.Capacitor&&Capacitor.Plugins&&Capacitor.Plugins.Print)") is True)
            web("Capacitor.Plugins.Print.print({title:'진료용 낙상 기록'}).then(()=>1)")
            check("안드로이드 인쇄 화면이 열림", wait(lambda: "printspooler" in top(), 20, 1), top())
            # 인쇄 화면이 맨 앞에 있을 때만 '뒤로' (이미 닫혔는데 누르면 앱이 '뒤로'로 바탕으로 내려감, 2026-11-23 한 번)
            for _ in range(3):
                if "printspooler" not in top():
                    break
                adb("shell", "input", "keyevent", "KEYCODE_BACK")
                wait(lambda: "printspooler" not in top(), 6, 1)   # 닫히는 동안 잠깐 맨 앞에 남으므로 기다린 뒤에 다시 봄
            check("뒤로 가면 앱으로 돌아옴", wait(lambda: PKG in top(), 10, 1), top())
        finally:
            adb("shell", "am", "force-stop", PKG)
            check("앱 크래시 없음", f"Process: {PKG}," not in adb("logcat", "-d", "-v", "raw", "-s", "AndroidRuntime:E"))
    failed = sum(line.startswith("FAIL") for line in results)
    print(f"{sum(line.startswith('PASS') for line in results)} PASS / {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
