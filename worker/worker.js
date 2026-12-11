// استقبال ويب هوك تيليجرام -> طابور Supabase -> تشغيل البوت على GitHub
const GH_OWNER = "eslamahmedyosef12-cyber";
const GH_REPO = "twist-bot";
const GH_WORKFLOW = "twist-bot.yml";
const INBOX = "twist:inbox";

async function enqueue(env, body) {
  const res = await fetch(env.SB_URL.replace(/\/+$/, "") + "/rest/v1/twistbot_inbox", {
    method: "POST",
    headers: {
      apikey: env.SB_KEY,
      Authorization: "Bearer " + env.SB_KEY,
      "Content-Type": "application/json",
      Prefer: "return=minimal",
    },
    body: JSON.stringify({ payload: JSON.parse(body) }),
  });
  if (!res.ok) {
    throw new Error("supabase " + res.status + " " + (await res.text()).slice(0, 120));
  }
}

async function dispatch(env) {
  const res = await fetch(
    `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/actions/workflows/${GH_WORKFLOW}/dispatches`,
    {
      method: "POST",
      headers: {
        Authorization: "Bearer " + env.GH_TOKEN,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "twist-bot-webhook",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ ref: "main" }),
    }
  );
  return res.status;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (request.method === "POST" && url.pathname === "/tg") {
      const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token");
      if (!secret || secret !== env.TG_SECRET) {
        return new Response("forbidden", { status: 403 });
      }
      const body = await request.text();
      try {
        await enqueue(env, body);
      } catch (err) {
        return new Response("queue error", { status: 500 });
      }
      ctx.waitUntil(dispatch(env));
      return new Response("ok", { status: 200 });
    }
    return new Response("twist-bot webhook alive", { status: 200 });
  },

  async scheduled(event, env, ctx) {
    ctx.waitUntil(dispatch(env));
  },
};
