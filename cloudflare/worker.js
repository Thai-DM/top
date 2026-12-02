/**
 * Cloudflare Worker — Free 24/7 Telegram Webhook bridge for GitHub Actions.
 *
 * Required Worker Secrets / Environment Variables:
 *   - TELEGRAM_BOT_TOKEN
 *   - ALLOWED_USER_ID
 *   - TELEGRAM_WEBHOOK_SECRET   (random secret string to verify Telegram requests)
 *   - GH_PAT                    (GitHub Fine-grained PAT: Actions R/W, Variables R/W)
 *   - GITHUB_REPO               (e.g. "username/tiktok-affiliate-bot")
 *   - GITHUB_WORKFLOW_FILE      (default: "pipeline.yml")
 *   - GITHUB_REF                (default: "main")
 *
 * Optional KV Binding:
 *   - BOT_KV                    (for buffering 2-5 photo albums & 2-step /update_flow)
 */

const URL_REGEX = /https?:\/\/\S+/i;

async function tgApi(env, method, body) {
  const res = await fetch(
    `https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
  return res.json();
}

async function reply(env, chatId, text, extra = {}) {
  return tgApi(env, "sendMessage", {
    chat_id: chatId,
    text,
    ...extra,
  });
}

async function ghApi(env, path, method = "GET", body = null) {
  const headers = {
    Authorization: `Bearer ${env.GH_PAT}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "cf-worker-tiktok-affiliate",
    "X-GitHub-Api-Version": "2022-11-28",
  };
  if (body !== null) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}${path}`, {
    method,
    headers,
    body: body !== null ? JSON.stringify(body) : undefined,
  });
  return res;
}

async function dispatchWorkflow(env, action, payload = "", caption = "") {
  const wf = env.GITHUB_WORKFLOW_FILE || "pipeline.yml";
  const ref = env.GITHUB_REF || "main";
  const res = await ghApi(env, `/actions/workflows/${wf}/dispatches`, "POST", {
    ref,
    inputs: {
      action: String(action),
      payload: String(payload || ""),
      caption: String(caption || ""),
    },
  });
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(`GitHub dispatch failed (${res.status}): ${errText}`);
  }
}

async function setRepoVariable(env, name, value) {
  const patchRes = await ghApi(env, `/actions/variables/${name}`, "PATCH", {
    name,
    value: String(value),
  });
  if (patchRes.status === 404) {
    const createRes = await ghApi(env, `/actions/variables`, "POST", {
      name,
      value: String(value),
    });
    if (!createRes.ok) {
      throw new Error(`Failed creating variable ${name}: ${await createRes.text()}`);
    }
    return;
  }
  if (!patchRes.ok) {
    throw new Error(`Failed updating variable ${name}: ${await patchRes.text()}`);
  }
}

async function handleCallback(env, callbackQuery) {
  const fromId = callbackQuery?.from?.id;
  if (String(fromId) !== String(env.ALLOWED_USER_ID)) {
    return;
  }

  const data = callbackQuery.data || "";
  const msg = callbackQuery.message;
  const chatId = msg?.chat?.id;
  const messageId = msg?.message_id;

  const [action, jobId] = data.split(":");
  if (!["approve_post", "approve_draft", "reject_job"].includes(action) || !jobId) {
    await tgApi(env, "answerCallbackQuery", {
      callback_query_id: callbackQuery.id,
      text: "Lệnh duyệt không hợp lệ.",
    });
    return;
  }

  await tgApi(env, "answerCallbackQuery", {
    callback_query_id: callbackQuery.id,
    text: `Đang gửi lệnh ${action} cho Job #${jobId}...`,
  });

  if (chatId && messageId) {
    await tgApi(env, "editMessageReplyMarkup", {
      chat_id: chatId,
      message_id: messageId,
      reply_markup: { inline_keyboard: [] },
    });
  }

  await dispatchWorkflow(env, action, jobId);
  if (chatId) {
    await reply(env, chatId, `⏳ Đã kích hoạt GitHub Actions xử lý \`${action}\` cho Job #${jobId}.`, {
      parse_mode: "Markdown",
    });
  }
}

async function handleDocument(env, message) {
  const chatId = message.chat.id;
  const doc = message.document;
  const caption = (message.caption || "").trim().toLowerCase();
  const filename = (doc.file_name || "").toLowerCase();

  let target = "";
  if (caption.includes("update_flow") || filename.includes("flow")) {
    target = "flow";
  } else if (caption.includes("update_tiktok") || filename.includes("tiktok")) {
    target = "tiktok";
  } else if (env.BOT_KV) {
    const pending = await env.BOT_KV.get(`pending_session:${chatId}`);
    if (pending === "flow" || pending === "tiktok") {
      target = pending;
      await env.BOT_KV.delete(`pending_session:${chatId}`);
    }
  }

  if (!target) {
    await reply(
      env,
      chatId,
      "⚠️ Hãy gửi file `.json` kèm chú thích `/update_flow` hoặc `/update_tiktok` (hoặc đặt tên file chứa `flow` / `tiktok`).",
      { parse_mode: "Markdown" }
    );
    return;
  }

  await dispatchWorkflow(env, "update_session", `${target}:${doc.file_id}`);
  await reply(
    env,
    chatId,
    `📤 Đang cập nhật nóng session \`${target}\` lên GitHub Secrets...`,
    { parse_mode: "Markdown" }
  );
}

async function handlePhoto(env, ctx, message) {
  const chatId = message.chat.id;
  const largest = message.photo[message.photo.length - 1];
  const fileId = largest.file_id;
  const caption = (message.caption || "").trim();

  if (message.media_group_id && env.BOT_KV) {
    const key = `album:${chatId}:${message.media_group_id}`;
    const existingRaw = await env.BOT_KV.get(key);
    const existing = existingRaw ? JSON.parse(existingRaw) : { fileIds: [], caption: "" };
    existing.fileIds.push(fileId);
    if (caption && !existing.caption) {
      existing.caption = caption;
    }
    const isLeader = !existingRaw;
    await env.BOT_KV.put(key, JSON.stringify(existing), { expirationTtl: 120 });

    if (isLeader) {
      ctx.waitUntil(
        (async () => {
          await new Promise((r) => setTimeout(r, 2200));
          const finalRaw = await env.BOT_KV.get(key);
          await env.BOT_KV.delete(key);
          if (!finalRaw) return;
          const finalData = JSON.parse(finalRaw);
          const ids = finalData.fileIds.slice(0, 5);
          await dispatchWorkflow(env, "photos", ids.join(","), finalData.caption || "");
          await reply(
            env,
            chatId,
            `🖼 Đã nhận album ${ids.length} ảnh -> Đang chạy pipeline trên GitHub Actions.`
          );
        })()
      );
    }
    return;
  }

  await dispatchWorkflow(env, "photos", fileId, caption);
  await reply(
    env,
    chatId,
    "🖼 Đã nhận ảnh -> Đang chạy pipeline trên GitHub Actions."
  );
}

async function handleText(env, message) {
  const chatId = message.chat.id;
  const text = (message.text || "").trim();

  if (text.startsWith("/start") || text.startsWith("/help")) {
    await reply(
      env,
      chatId,
      "🤖 *TikTok Affiliate Zero-Touch (Cloudflare + GitHub Actions)*\n\n" +
        "• `/status` — Xem trạng thái & số video hôm nay\n" +
        "• `/scan` — Ép chạy ngay 1 luồng tự quét -> dựng video -> đăng\n" +
        "• `/mode <AUTO_POST|AUTO_DRAFT|APPROVAL>` — Đổi chế độ đăng\n" +
        "• `/pause` | `/resume` — Tạm dừng / Bật lại lịch tự động (9h & 19h)\n" +
        "• `/update_flow` — Cập nhật `google_flow.json` (gửi file kèm caption `/update_flow`)\n" +
        "• `/update_tiktok` — Cập nhật `tiktok.json` (gửi file kèm caption `/update_tiktok`)\n\n" +
        "📌 Gửi trực tiếp **link sản phẩm** hoặc **ảnh sản phẩm** để tạo video ngay.",
      { parse_mode: "Markdown" }
    );
    return;
  }

  if (text === "/status") {
    await dispatchWorkflow(env, "status");
    await reply(env, chatId, "⏳ Đang truy vấn trạng thái từ GitHub Actions (chờ ~15–30s)...");
    return;
  }

  if (text === "/scan") {
    await dispatchWorkflow(env, "scan");
    await reply(env, chatId, "🔍 Đã kích hoạt GitHub Actions quét sản phẩm & dựng video!");
    return;
  }

  if (text.startsWith("/mode")) {
    const arg = text.replace("/mode", "").trim().toUpperCase();
    if (!["AUTO_POST", "AUTO_DRAFT", "APPROVAL"].includes(arg)) {
      await reply(
        env,
        chatId,
        "⚠️ Sai cú pháp. Dùng: `/mode AUTO_POST`, `/mode AUTO_DRAFT`, hoặc `/mode APPROVAL`",
        { parse_mode: "Markdown" }
      );
      return;
    }
    await setRepoVariable(env, "PUBLISH_MODE", arg);
    await reply(env, chatId, `✅ Đã đổi chế độ đăng sang \`${arg}\`.`, {
      parse_mode: "Markdown",
    });
    return;
  }

  if (text === "/pause") {
    await setRepoVariable(env, "AUTO_SCAN_ENABLED", "false");
    await reply(env, chatId, "⏸ Đã TẠM DỪNG lịch chạy tự động.");
    return;
  }

  if (text === "/resume") {
    await setRepoVariable(env, "AUTO_SCAN_ENABLED", "true");
    await reply(env, chatId, "🟢 Đã BẬT LẠI lịch chạy tự động (9h & 19h).");
    return;
  }

  if (text === "/update_flow" || text === "/update_tiktok") {
    const target = text === "/update_flow" ? "flow" : "tiktok";
    if (env.BOT_KV) {
      await env.BOT_KV.put(`pending_session:${chatId}`, target, { expirationTtl: 300 });
      await reply(env, chatId, `📤 Vui lòng gửi file \`.json\` mới cho \`${target}\` ngay bây giờ.`, {
        parse_mode: "Markdown",
      });
    } else {
      await reply(
        env,
        chatId,
        `📤 Hãy gửi file \`.json\` mới kèm chú thích (caption) là \`${text}\`.`,
        { parse_mode: "Markdown" }
      );
    }
    return;
  }

  const match = text.match(URL_REGEX);
  if (match) {
    const url = match[0];
    await dispatchWorkflow(env, "url", url);
    await reply(env, chatId, `🔗 Đã nhận liên kết -> Đang chạy pipeline trên GitHub Actions.`);
    return;
  }

  await reply(
    env,
    chatId,
    "💡 Gửi **link sản phẩm**, **ảnh sản phẩm**, hoặc `/help` để xem lệnh.",
    { parse_mode: "Markdown" }
  );
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return new Response(JSON.stringify({ status: "ok" }), {
        headers: { "Content-Type": "application/json" },
      });
    }

    // One-time browser helper to register Telegram Webhook URL
    if (request.method === "GET" && url.pathname === "/setup-webhook") {
      if (url.searchParams.get("secret") !== env.TELEGRAM_WEBHOOK_SECRET) {
        return new Response("Forbidden", { status: 403 });
      }
      const webhookUrl = `${url.origin}/webhook`;
      const res = await tgApi(env, "setWebhook", {
        url: webhookUrl,
        secret_token: env.TELEGRAM_WEBHOOK_SECRET,
      });
      return new Response(JSON.stringify({ webhookUrl, telegram: res }, null, 2), {
        headers: { "Content-Type": "application/json" },
      });
    }

    if (request.method !== "POST" || url.pathname !== "/webhook") {
      return new Response("TikTok Affiliate Webhook Active", { status: 200 });
    }

    const headerSecret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
    if (env.TELEGRAM_WEBHOOK_SECRET && headerSecret !== env.TELEGRAM_WEBHOOK_SECRET) {
      return new Response("Unauthorized", { status: 401 });
    }

    const update = await request.json();

    try {
      if (update.callback_query) {
        await handleCallback(env, update.callback_query);
      } else if (update.message) {
        const msg = update.message;
        if (String(msg?.from?.id) !== String(env.ALLOWED_USER_ID)) {
          return new Response("Ignored", { status: 200 });
        }
        if (msg.document) {
          await handleDocument(env, msg);
        } else if (msg.photo) {
          await handlePhoto(env, ctx, msg);
        } else if (msg.text) {
          await handleText(env, msg);
        }
      }
    } catch (err) {
      const chatId = update?.message?.chat?.id || update?.callback_query?.message?.chat?.id;
      if (chatId) {
        await reply(env, chatId, `❌ Lỗi Cloudflare Worker: ${err.message}`);
      }
    }

    return new Response("OK", { status: 200 });
  },
};

