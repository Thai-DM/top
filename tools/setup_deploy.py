"""One-click automated deployment helper for GitHub Actions + Cloudflare Workers.

Run locally on Windows:
    python tools/setup_deploy.py
    python tools/setup_deploy.py --cf-only   # Skip GitHub upload, deploy Cloudflare Worker only

Automatically caches entered values into local .env (git-ignored) so you never
have to re-paste keys if you re-run the script.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from nacl import encoding as nacl_encoding
from nacl import public as nacl_public

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT_DIR / ".env"
FLOW_B64_PATH = ROOT_DIR / "sessions_export" / "google_flow_b64.txt"
TIKTOK_B64_PATH = ROOT_DIR / "sessions_export" / "tiktok_b64.txt"
WORKER_JS_PATH = ROOT_DIR / "cloudflare" / "worker.js"


def _load_local_env() -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not ENV_PATH.exists():
        return values
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip()
    return values


def _save_local_env(values: Dict[str, str]) -> None:
    existing = _load_local_env()
    existing.update({k: v for k, v in values.items() if v})
    lines = [f"{k}={v}" for k, v in existing.items()]
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _mask(val: str) -> str:
    if len(val) <= 10:
        return val
    return f"{val[:5]}...{val[-4:]}"


def _prompt(
    label: str,
    env_key: str,
    saved: Dict[str, str],
    default: str = "",
    required: bool = True,
    secret: bool = False,
) -> str:
    cached = saved.get(env_key, "") or os.getenv(env_key, "").strip()
    effective_default = cached or default
    if effective_default:
        shown = _mask(effective_default) if secret and cached else effective_default
        suffix = f" [Enter để dùng: {shown}]"
    else:
        suffix = ""

    while True:
        val = input(f"• {label}{suffix}: ").strip()
        if not val and effective_default:
            return effective_default
        if val or not required:
            return val
        print("  ⚠️ Trường này không được để trống.")


def _encrypt_secret(public_key_b64: str, value: str) -> str:
    pk = nacl_public.PublicKey(
        public_key_b64.encode("utf-8"), nacl_encoding.Base64Encoder()
    )
    box = nacl_public.SealedBox(pk)
    encrypted = box.encrypt(value.encode("utf-8"))
    return base64.b64encode(encrypted).decode("utf-8")


def upload_github_config(
    repo: str,
    gh_pat: str,
    secrets_map: Dict[str, str],
    vars_map: Dict[str, str],
) -> None:
    headers = {
        "Authorization": f"Bearer {gh_pat}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    with httpx.Client(timeout=30.0, headers=headers) as client:
        pk_resp = client.get(
            f"https://api.github.com/repos/{repo}/actions/secrets/public-key"
        )
        pk_resp.raise_for_status()
        pk_data = pk_resp.json()
        key_id = pk_data["key_id"]
        pub_key = pk_data["key"]

        for name, value in secrets_map.items():
            if not value:
                continue
            encrypted = _encrypt_secret(pub_key, value)
            resp = client.put(
                f"https://api.github.com/repos/{repo}/actions/secrets/{name}",
                json={"encrypted_value": encrypted, "key_id": key_id},
            )
            resp.raise_for_status()
            print(f"  ✅ GitHub Secret: {name}")

        for name, value in vars_map.items():
            patch_resp = client.patch(
                f"https://api.github.com/repos/{repo}/actions/variables/{name}",
                json={"name": name, "value": value},
            )
            if patch_resp.status_code == 404:
                create_resp = client.post(
                    f"https://api.github.com/repos/{repo}/actions/variables",
                    json={"name": name, "value": value},
                )
                create_resp.raise_for_status()
            else:
                patch_resp.raise_for_status()
            print(f"  ✅ GitHub Variable: {name} = {value}")


def _ensure_kv_namespace(
    client: httpx.Client, account_id: str, title: str = "tiktok_bot_kv"
) -> Optional[str]:
    try:
        list_resp = client.get(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/storage/kv/namespaces"
        )
        if list_resp.status_code == 200:
            for item in list_resp.json().get("result", []):
                if item.get("title") == title:
                    return item.get("id")
        create_resp = client.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/storage/kv/namespaces",
            json={"title": title},
        )
        if create_resp.status_code in (200, 201):
            return create_resp.json().get("result", {}).get("id")
    except Exception:
        pass
    return None


def deploy_cloudflare_worker(
    account_id: str,
    cf_token: str,
    worker_name: str,
    repo: str,
    gh_pat: str,
    tg_token: str,
    allowed_user_id: str,
    webhook_secret: str,
) -> str:
    if not WORKER_JS_PATH.exists():
        raise FileNotFoundError(f"Không tìm thấy {WORKER_JS_PATH}")

    headers = {"Authorization": f"Bearer {cf_token}"}
    with httpx.Client(timeout=45.0, headers=headers) as client:
        bindings: List[Dict[str, Any]] = [
            {"type": "plain_text", "name": "GITHUB_REPO", "text": repo},
            {"type": "plain_text", "name": "GITHUB_WORKFLOW_FILE", "text": "pipeline.yml"},
            {"type": "plain_text", "name": "GITHUB_REF", "text": "main"},
            {"type": "secret_text", "name": "TELEGRAM_WEBHOOK_SECRET", "text": webhook_secret},
        ]
        if allowed_user_id:
            bindings.append({"type": "plain_text", "name": "ALLOWED_USER_ID", "text": allowed_user_id})
        if tg_token:
            bindings.append({"type": "secret_text", "name": "TELEGRAM_BOT_TOKEN", "text": tg_token})
        if gh_pat:
            bindings.append({"type": "secret_text", "name": "GH_PAT", "text": gh_pat})

        kv_id = _ensure_kv_namespace(client, account_id)
        if kv_id:
            bindings.append({"type": "kv_namespace", "name": "BOT_KV", "namespace_id": kv_id})
            print(f"  ✅ Đã gắn Cloudflare KV Namespace (BOT_KV={kv_id})")

        metadata = {
            "main_module": "worker.js",
            "compatibility_date": "2024-11-01",
            "bindings": bindings,
        }

        worker_code = WORKER_JS_PATH.read_bytes()
        files = {
            "metadata": (
                "metadata.json",
                json.dumps(metadata).encode("utf-8"),
                "application/json",
            ),
            "worker.js": (
                "worker.js",
                worker_code,
                "application/javascript+module",
            ),
        }

        upload_resp = client.put(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/workers/scripts/{worker_name}",
            files=files,
        )
        upload_resp.raise_for_status()
        print(f"  ✅ Đã upload Worker '{worker_name}'")

        sub_resp = client.get(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/workers/subdomain"
        )
        if sub_resp.status_code == 404:
            auto_sub = f"tt-{account_id[:10].lower()}"
            print(f"  ℹ️ Tài khoản Cloudflare chưa có subdomain workers.dev -> đang tạo '{auto_sub}.workers.dev'...")
            create_sub = client.put(
                f"https://api.cloudflare.com/client/v4/accounts/{account_id}/workers/subdomain",
                json={"subdomain": auto_sub},
            )
            if create_sub.status_code in (200, 201):
                subdomain = create_sub.json()["result"]["subdomain"]
            else:
                raise RuntimeError(
                    "Tài khoản Cloudflare chưa kích hoạt workers.dev subdomain. "
                    "Hãy vào dash.cloudflare.com -> Workers & Pages -> bấm tạo subdomain miễn phí 1 lần rồi chạy lại."
                )
        else:
            sub_resp.raise_for_status()
            subdomain = sub_resp.json()["result"]["subdomain"]

        sub_enable = client.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account_id}/workers/scripts/{worker_name}/subdomain",
            json={"enabled": True},
        )
        if sub_enable.status_code not in (200, 201):
            print(f"  ⚠️ Lưu ý bật workers.dev subdomain: {sub_enable.text}")

        worker_url = f"https://{worker_name}.{subdomain}.workers.dev"
        print(f"  ✅ Worker URL: {worker_url}")

    if tg_token:
        tg_resp = httpx.post(
            f"https://api.telegram.org/bot{tg_token}/setWebhook",
            json={
                "url": f"{worker_url}/webhook",
                "secret_token": webhook_secret,
            },
            timeout=20.0,
        )
        tg_resp.raise_for_status()
        tg_data = tg_resp.json()
        if not tg_data.get("ok"):
            raise RuntimeError(f"Telegram setWebhook lỗi: {tg_data}")
        print("  ✅ Đã gắn Telegram Webhook thành công!")
    else:
        print("  ℹ️ Chưa có TELEGRAM_BOT_TOKEN trong .env nên bỏ qua bước setWebhook tự động.")
    return worker_url


def main() -> None:
    parser = argparse.ArgumentParser(description="Setup GitHub Actions + Cloudflare Worker")
    parser.add_argument(
        "--cf-only",
        action="store_true",
        help="Chỉ nhập Cloudflare Token + Account ID để deploy Worker.",
    )
    args = parser.parse_args()

    print("=== CÀI ĐẶT TỰ ĐỘNG GITHUB ACTIONS + CLOUDFLARE WORKER ===\n")
    saved = _load_local_env()

    if not args.cf_only:
        repo = _prompt("GitHub Repo", "GITHUB_REPO", saved, default="Thai-DM/top")
        gh_pat = _prompt("GitHub Fine-grained PAT (GH_PAT)", "GH_PAT", saved, secret=True)
        tg_token = _prompt("TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_TOKEN", saved, secret=True)
        allowed_user_id = _prompt("ALLOWED_USER_ID", "ALLOWED_USER_ID", saved)

        _save_local_env(
            {
                "GITHUB_REPO": repo,
                "GH_PAT": gh_pat,
                "TELEGRAM_BOT_TOKEN": tg_token,
                "ALLOWED_USER_ID": allowed_user_id,
            }
        )

        if not FLOW_B64_PATH.exists() or not TIKTOK_B64_PATH.exists():
            raise FileNotFoundError(
                "Không tìm thấy sessions_export/google_flow_b64.txt hoặc tiktok_b64.txt."
            )
        flow_b64 = FLOW_B64_PATH.read_text(encoding="utf-8").strip()
        tiktok_b64 = TIKTOK_B64_PATH.read_text(encoding="utf-8").strip()

        flow_url = _prompt(
            "FLOW_PROJECT_URL",
            "FLOW_PROJECT_URL",
            saved,
            default="https://labs.google/fx/tools/flow",
        )
        target_category = _prompt(
            "TARGET_CATEGORY (ngành hàng)", "TARGET_CATEGORY", saved, default="Gia dụng"
        )
        publish_mode = _prompt(
            "PUBLISH_MODE (APPROVAL / AUTO_DRAFT / AUTO_POST)",
            "PUBLISH_MODE",
            saved,
            default="APPROVAL",
        ).upper()
        max_posts = _prompt("MAX_POSTS_PER_DAY", "MAX_POSTS_PER_DAY", saved, default="2")

        _save_local_env(
            {
                "FLOW_PROJECT_URL": flow_url,
                "TARGET_CATEGORY": target_category,
                "PUBLISH_MODE": publish_mode,
                "MAX_POSTS_PER_DAY": max_posts,
            }
        )

        print("\n--- Đang đẩy Secrets & Variables lên GitHub ---")
        upload_github_config(
            repo=repo,
            gh_pat=gh_pat,
            secrets_map={
                "TELEGRAM_BOT_TOKEN": tg_token,
                "ALLOWED_USER_ID": allowed_user_id,
                "FLOW_PROJECT_URL": flow_url,
                "GOOGLE_FLOW_SESSION_B64": flow_b64,
                "TIKTOK_SESSION_B64": tiktok_b64,
                "GH_PAT": gh_pat,
            },
            vars_map={
                "AUTO_SCAN_ENABLED": "true",
                "TARGET_CATEGORY": target_category,
                "MAX_POSTS_PER_DAY": max_posts,
                "PUBLISH_MODE": publish_mode,
            },
        )
    else:
        repo = saved.get("GITHUB_REPO") or "Thai-DM/top"
        gh_pat = saved.get("GH_PAT", "")
        tg_token = saved.get("TELEGRAM_BOT_TOKEN", "")
        allowed_user_id = saved.get("ALLOWED_USER_ID", "")
        print(f"⏭ Chế độ --cf-only (Repo: {repo}) — chỉ nhập thông tin Cloudflare.")

    print("\n--- Cấu hình Cloudflare Worker ---")
    cf_token = _prompt(
        "Cloudflare API Token", "CF_API_TOKEN", saved, required=args.cf_only, secret=True
    )
    webhook_secret = saved.get("TELEGRAM_WEBHOOK_SECRET") or secrets.token_urlsafe(24)

    if cf_token:
        cf_account_id = _prompt("Cloudflare Account ID", "CF_ACCOUNT_ID", saved)
        worker_name = _prompt(
            "Tên Cloudflare Worker",
            "CF_WORKER_NAME",
            saved,
            default="tiktok-affiliate-bot",
        )
        _save_local_env(
            {
                "CF_API_TOKEN": cf_token,
                "CF_ACCOUNT_ID": cf_account_id,
                "CF_WORKER_NAME": worker_name,
                "TELEGRAM_WEBHOOK_SECRET": webhook_secret,
            }
        )
        print("\n--- Đang deploy Worker & gắn Telegram Webhook ---")
        worker_url = deploy_cloudflare_worker(
            account_id=cf_account_id,
            cf_token=cf_token,
            worker_name=worker_name,
            repo=repo,
            gh_pat=gh_pat,
            tg_token=tg_token,
            allowed_user_id=allowed_user_id,
            webhook_secret=webhook_secret,
        )
        print(f"\n🎉 Đã deploy Cloudflare Worker tại: {worker_url}")
        if not (tg_token and gh_pat and allowed_user_id):
            print("\n⚠️ Lưu ý bước cuối trên trang Cloudflare Worker -> Settings -> Variables and Secrets:")
            print("   Hãy thêm nốt 3 biến còn thiếu: TELEGRAM_BOT_TOKEN, ALLOWED_USER_ID, GH_PAT")
            print("   Sau đó mở trình duyệt vào link sau 1 lần để nối Telegram:")
            print(f"   {worker_url}/setup-webhook?secret={webhook_secret}")
        else:
            print("Hãy mở Telegram và nhắn /status cho bot để kiểm tra!")
    else:
        print("\n⚠️ Chưa nhập Cloudflare API Token nên chưa deploy Worker.")
        print("Khi nào lấy xong Cloudflare API Token, chạy lại nhanh bằng:")
        print("  python tools/setup_deploy.py --cf-only")


if __name__ == "__main__":
    main()
