"""Local Windows helper script to log in once to Google Flow and TikTok Studio.

Launches your native Chrome/Edge browser WITHOUT Playwright attached during login
so Google and TikTok do not trigger anti-bot login blocks. After you press ENTER,
it briefly attaches via CDP to export Playwright storage_state JSON and Base64 .txt.
"""

from __future__ import annotations

import argparse
import base64
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Optional, Tuple

from playwright.sync_api import sync_playwright

OUTPUT_DIR = Path("sessions_export")
PROFILE_DIR = OUTPUT_DIR / ".browser_profile"


def _encode_file_to_b64(json_path: Path, txt_path: Path) -> None:
    raw = json_path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    txt_path.write_text(b64, encoding="utf-8")


def _find_native_browser() -> Optional[str]:
    """Locate native Google Chrome or Microsoft Edge executable on Windows/macOS/Linux."""
    candidates = [
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chrome"),
        shutil.which("msedge"),
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return str(Path(path))
    return None


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_cdp(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def _capture_via_native_browser(
    browser_exe: str,
    name: str,
    start_url: str,
    json_path: Path,
    txt_path: Path,
    instructions: str,
) -> None:
    """Launch pure native browser (zero Playwright fingerprint) and attach CDP only on export."""
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    port = _find_free_port()

    cmd = [
        browser_exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={PROFILE_DIR.resolve()}",
        "--no-first-run",
        "--no-default-browser-check",
        "--start-maximized",
        start_url,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if not _wait_for_cdp(port):
        proc.terminate()
        raise RuntimeError(
            "Không mở được cổng debug của Chrome/Edge. "
            "Hãy thử đóng các tiến trình Chrome ẩn hoặc chạy lại."
        )

    print(f"\n=== ĐĂNG NHẬP {name.upper()} (Native Browser) ===")
    print(instructions)
    input(
        f"\n👉 Sau khi đăng nhập hoàn tất vào {name} trên trình duyệt, "
        "hãy nhấn ENTER tại đây để xuất cookie/session..."
    )

    try:
        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            if not browser.contexts:
                raise RuntimeError("Không tìm thấy browser context nào đang mở.")
            context = browser.contexts[0]
            context.storage_state(path=str(json_path))
            _encode_file_to_b64(json_path, txt_path)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def _capture_via_playwright_fallback(
    name: str,
    start_url: str,
    json_path: Path,
    txt_path: Path,
    instructions: str,
) -> None:
    """Fallback using Playwright persistent context when native Chrome/Edge is unavailable."""
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"\n=== ĐĂNG NHẬP {name.upper()} (Playwright Fallback) ===")
    print(instructions)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR.resolve()),
            headless=False,
            no_viewport=True,
            locale="vi-VN",
            ignore_default_args=["--enable-automation"],
            args=[
                "--disable-blink-features=AutomationControlled",
                "--start-maximized",
            ],
        )
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(start_url, wait_until="domcontentloaded", timeout=60000)

        input(
            f"\n👉 Sau khi đăng nhập hoàn tất vào {name} trên trình duyệt, "
            "hãy nhấn ENTER tại đây để xuất cookie/session..."
        )
        context.storage_state(path=str(json_path))
        _encode_file_to_b64(json_path, txt_path)
        context.close()


def _capture_session(
    name: str,
    start_url: str,
    json_name: str,
    b64_name: str,
    instructions: str,
) -> Tuple[Path, Path]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUTPUT_DIR / json_name
    txt_path = OUTPUT_DIR / b64_name

    native_exe = _find_native_browser()
    if native_exe:
        _capture_via_native_browser(
            native_exe, name, start_url, json_path, txt_path, instructions
        )
    else:
        _capture_via_playwright_fallback(
            name, start_url, json_path, txt_path, instructions
        )

    print(f"✅ Đã xuất JSON:   {json_path.resolve()}")
    print(f"✅ Đã xuất Base64: {txt_path.resolve()}")
    return json_path, txt_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Đăng nhập 1 lần trên Windows để xuất session JSON & Base64 cho HF Spaces."
    )
    parser.add_argument(
        "--target",
        choices=["all", "flow", "tiktok"],
        default="all",
        help="Chọn dịch vụ cần lấy session (mặc định: all).",
    )
    parser.add_argument(
        "--flow-url",
        default=os.getenv("FLOW_PROJECT_URL", "https://labs.google/fx/tools/flow"),
        help="URL dự án Google Flow.",
    )
    args = parser.parse_args()

    if args.target in ("all", "flow"):
        _capture_session(
            name="Google Flow",
            start_url=args.flow_url,
            json_name="google_flow.json",
            b64_name="google_flow_b64.txt",
            instructions=(
                "1. Đăng nhập tài khoản Google của bạn trên cửa sổ trình duyệt vừa mở.\n"
                "2. Đảm bảo bạn đã mở được giao diện tạo video Google Flow (Veo 3.1)."
            ),
        )

    if args.target in ("all", "tiktok"):
        _capture_session(
            name="TikTok Studio & Affiliate",
            start_url="https://www.tiktok.com/tiktokstudio/upload",
            json_name="tiktok.json",
            b64_name="tiktok_b64.txt",
            instructions=(
                "1. Đăng nhập tài khoản TikTok Affiliate của bạn.\n"
                "   💡 MẸO: Nếu nhập mật khẩu bị chặn/lỗi bảo mật, hãy chọn 'Dùng mã QR' rồi quét bằng app TikTok trên điện thoại.\n"
                "2. Đảm bảo trang TikTok Studio Upload hiển thị bình thường trước khi bấm ENTER."
            ),
        )

    print("\n🎉 Hoàn tất! Copy nội dung trong các file *_b64.txt dán vào Hugging Face Spaces Secrets,")
    print("hoặc gửi trực tiếp file *.json qua Telegram bằng lệnh /update_flow và /update_tiktok.")


if __name__ == "__main__":
    main()
