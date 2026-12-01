import { getStore } from "@netlify/blobs";
import fs from "node:fs";
import path from "node:path";

export const config = {
  path: "/api/*",
};

const jsonRes = (data, status = 200) =>
  new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json",
      "Cache-Control": "no-store, no-cache, must-revalidate",
    },
  });

function loadBundledJson(relPath, fallback) {
  try {
    const fullPath = path.resolve(process.cwd(), relPath);
    if (fs.existsSync(fullPath)) {
      return JSON.parse(fs.readFileSync(fullPath, "utf-8"));
    }
  } catch (e) {
    console.warn(`Failed reading ${relPath}:`, e);
  }
  return fallback;
}

async function getAppStore() {
  return getStore("relayops-state");
}

async function getState(store, key, fallbackFile, defaultVal) {
  const cached = await store.get(key, { type: "json" });
  if (cached !== null) return cached;
  const seeded = fallbackFile ? loadBundledJson(fallbackFile, defaultVal) : defaultVal;
  await store.setJSON(key, seeded);
  return seeded;
}

function buildExport(drafts) {
  return drafts
    .filter((item) => ["approved", "edited", "rejected"].includes(item.status))
    .map((item) => {
      const d = item.draft;
      const status = item.status;
      return {
        id: item.id,
        company_name: item.company_name,
        website: item.website,
        category: item.category || "target",
        review_decision: {
          status,
          ready_to_send: status === "approved" || status === "edited",
          reviewed_at: item.reviewed_at || new Date().toISOString(),
          reviewer_notes: item.reviewer_notes || "Reviewed via Netlify Gateway",
        },
        final_outreach_assets: {
          research_brief: [
            d.research_brief.line_1_overview,
            d.research_brief.line_2_pain_point,
            d.research_brief.line_3_buying_trigger,
          ],
          fit_score: d.fit_score.score,
          fit_score_reason: d.fit_score.one_line_reason,
          linkedin_note: item.edited_linkedin_note || d.linkedin_note,
          email_subject: item.edited_subject || d.email_draft.subject,
          email_body: item.edited_body || d.email_draft.body,
        },
        grounding_evidence: item.evidence || {},
      };
    });
}

async function fetchWebsite(rawUrl) {
  let targetUrl = rawUrl.trim();
  if (!/^https?:\/\//i.test(targetUrl)) targetUrl = `https://${targetUrl}`;
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    const res = await fetch(targetUrl, {
      signal: controller.signal,
      redirect: "follow",
      headers: {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36",
        Accept: "text/html,application/xhtml+xml",
      },
    });
    clearTimeout(timer);
    if (!res.ok) {
      return { url: targetUrl, status: "failed", status_code: res.status, error_reason: `HTTP ${res.status}` };
    }
    const html = await res.text();
    const titleMatch = html.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    const descMatch =
      html.match(/<meta[^>]*name=["']description["'][^>]*content=["']([^"']+)["']/i) ||
      html.match(/<meta[^>]*content=["']([^"']+)["'][^>]*name=["']description["']/i) ||
      html.match(/<meta[^>]*property=["']og:description["'][^>]*content=["']([^"']+)["']/i);
    const title = titleMatch ? titleMatch[1].replace(/\s+/g, " ").trim() : null;
    const description = descMatch ? descMatch[1].replace(/\s+/g, " ").trim() : null;
    const textOnly = html
      .replace(/<script[\s\S]*?<\/script>/gi, " ")
      .replace(/<style[\s\S]*?<\/style>/gi, " ")
      .replace(/<[^>]+>/g, " ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 3000);

    return {
      url: res.url || targetUrl,
      status: "success",
      status_code: res.status,
      title,
      description,
      content_snippet: textOnly,
    };
  } catch (err) {
    return { url: targetUrl, status: "failed", error_reason: err.message || "Fetch failed" };
  }
}

async function fetchGoogleNews(companyName, website, webData) {
  let domain = "";
  try {
    domain = new URL(website).hostname.replace(/^www\./, "");
  } catch {
    domain = website;
  }
  const corpus = `${webData.title || ""} ${webData.description || ""}`.toLowerCase();
  const verticals = ["fintech", "banking", "startup", "ecommerce", "scheduling", "software", "platform", "ai", "cloud"];
  const matched = verticals.filter((v) => corpus.includes(v)).slice(0, 3);
  const contextClause = matched.length ? [`"${domain}"`, ...matched].join(" OR ") : `"${domain}" OR software OR company`;
  const query = `"${companyName}" (${contextClause})`;
  const rssUrl = `https://news.google.com/rss/search?q=${encodeURIComponent(query)}&hl=en-US&gl=US&ceid=US:en`;

  try {
    const res = await fetch(rssUrl, { headers: { "User-Agent": "Mozilla/5.0" } });
    if (!res.ok) return { query, items: [] };
    const xml = await res.text();
    const items = [];
    const itemRegex = /<item>([\s\S]*?)<\/item>/gi;
    let m;
    while ((m = itemRegex.exec(xml)) !== null && items.length < 4) {
      const block = m[1];
      const title = (block.match(/<title>([\s\S]*?)<\/title>/i)?.[1] || "").replace(/<!\[CDATA\[|\]\]>/g, "").trim();
      const link = (block.match(/<link>([\s\S]*?)<\/link>/i)?.[1] || "").trim();
      const pubDate = (block.match(/<pubDate>([\s\S]*?)<\/pubDate>/i)?.[1] || "").trim();
      const source = (block.match(/<source[^>]*>([\s\S]*?)<\/source>/i)?.[1] || "Google News").trim();
      if (title) items.push({ title, link, published: pubDate, source, is_relevant: true });
    }
    return { query, items };
  } catch {
    return { query, items: [] };
  }
}

async function generateDraftWithAI({ companyName, website, category, webData, newsItems, geminiKey, appConfig }) {
  const seller = appConfig.seller || { agency_name: "RelayOps Studio" };
  const topNews = newsItems[0]?.title || null;

  if (geminiKey) {
    const prompt = `You are a senior B2B sales researcher for ${seller.agency_name}.
Value Proposition: ${seller.value_proposition || ""}
ICP: ${JSON.stringify(appConfig.ideal_client_profile || {})}
Scoring Rubric (100 pts): ${JSON.stringify(appConfig.scoring_rubric || {})}

Target Company: ${companyName} (${website})
Website Title: ${webData.title || "N/A"}
Website Description: ${webData.description || "N/A"}
Website Snippet: ${(webData.content_snippet || "").slice(0, 1800)}
Recent News: ${newsItems.map((n) => `- ${n.title} (${n.source})`).join("\n") || "None"}

Return ONLY valid JSON:
{
  "research_brief": {
    "line_1_overview": "1-sentence overview",
    "line_2_pain_point": "1 likely operational bottleneck",
    "line_3_buying_trigger": "1 verified trigger from news or website"
  },
  "fit_score": { "score": 0-100, "one_line_reason": "1 sentence" },
  "linkedin_note": "<= 300 chars personalized note",
  "email_draft": { "subject": "short subject", "body": "3-4 concise sentences" },
  "evidence_cited": ["fact 1"],
  "confidence": "high" | "medium" | "low",
  "warnings": []
}`;
    try {
      const res = await fetch(
        `https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key=${geminiKey}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            contents: [{ role: "user", parts: [{ text: prompt }] }],
            generationConfig: { response_mime_type: "application/json", temperature: 0.2 },
          }),
        }
      );
      if (res.ok) {
        const data = await res.json();
        const raw = data?.candidates?.[0]?.content?.parts?.[0]?.text;
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed.linkedin_note && parsed.linkedin_note.length > 300) {
            parsed.linkedin_note = parsed.linkedin_note.slice(0, 297).trimEnd() + "...";
          }
          return { company_name: companyName, website, category, ...parsed };
        }
      }
    } catch (e) {
      console.warn("Gemini call failed, using deterministic fallback:", e.message);
    }
  }

  // Deterministic fallback grounded in real scraped data
  const corpus = `${webData.title || ""} ${webData.description || ""} ${webData.content_snippet || ""} ${topNews || ""}`.toLowerCase();
  const isGamingB2C = ["game", "gaming", "fortnite", "epic games", "esports", "player", "entertainment"].some((k) => corpus.includes(k));
  const isB2B = ["b2b", "saas", "api", "workflow", "enterprise", "platform", "developer", "analytics", "crm", "fintech", "software", "ecommerce"].some((k) => corpus.includes(k));

  let score = 76;
  let reason = "Synthesized from live website and news signals.";
  let pain = "Manual handoffs across customer onboarding, support triage, and internal data sync as volume grows.";

  if (isGamingB2C && !isB2B) {
    score = 42;
    reason = "Low B2B alignment (8/30): primarily a B2C gaming/entertainment brand outside our B2B SaaS ICP.";
    pain = "High-volume player support triage and community moderation rather than B2B SaaS RevOps workflows.";
  } else if (isB2B) {
    score = 84;
    reason = "Strong B2B/software alignment with clear operational workflow automation potential.";
  }

  const overview = webData.description
    ? webData.description.slice(0, 200)
    : webData.title
      ? `${companyName} (${webData.title.slice(0, 120)}).`
      : `${companyName} (${website}) — website content could not be extracted; manual review recommended.`;

  const trigger = topNews
    ? `Recent news signal: '${topNews}'`
    : "No recent public news trigger detected; verify company updates manually.";

  let liNote = `Hi from ${seller.agency_name}—been following ${companyName}'s growth. We help scaling teams automate customer onboarding and ops triage without engineering drag. Would love to connect!`;
  if (liNote.length > 300) liNote = liNote.slice(0, 297) + "...";

  return {
    company_name: companyName,
    website,
    category,
    research_brief: {
      line_1_overview: overview,
      line_2_pain_point: pain,
      line_3_buying_trigger: trigger,
    },
    fit_score: { score, one_line_reason: reason },
    linkedin_note: liNote,
    email_draft: {
      subject: `quick question on ${companyName}'s ops workflows`,
      body: `Hi team,\n\nNoticed ${companyName}'s recent updates. As customer and operational volume scales, manual handoffs between intake, CRM, and support often start eating up high-value hours.\n\nAt ${seller.agency_name}, we build lightweight AI triage copilots and automated routing pipelines so your team stays lean.\n\nOpen to a brief 10-minute chat next week to compare notes?`,
    },
    evidence_cited: [topNews ? `Google News: ${topNews}` : null, webData.description ? `Website: ${webData.description.slice(0, 90)}` : null].filter(Boolean),
    confidence: webData.status === "success" && newsItems.length ? "high" : webData.status === "success" ? "medium" : "low",
    warnings: webData.status !== "success" ? [`Website unreachable (${webData.error_reason}).`] : [],
  };
}

export default async (req) => {
  const url = new URL(req.url);
  const pathname = url.pathname;
  const method = req.method.toUpperCase();
  const store = await getAppStore();

  // 1. Drafts CRUD
  if (pathname === "/api/drafts" && method === "GET") {
    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    return jsonRes(drafts);
  }

  if (pathname.startsWith("/api/drafts/") && method === "DELETE") {
    const itemId = decodeURIComponent(pathname.replace("/api/drafts/", ""));
    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    const target = drafts.find((d) => d.id === itemId);
    if (!target) return jsonRes({ detail: "Draft not found" }, 404);
    const updated = drafts.filter((d) => d.id !== itemId);
    await store.setJSON("drafts", updated);
    return jsonRes({ status: "success", deleted_id: itemId });
  }

  // 2. Review Decision
  if (pathname.startsWith("/api/review/") && method === "POST") {
    const itemId = decodeURIComponent(pathname.replace("/api/review/", ""));
    const payload = await req.json();
    const action = (payload.action || "").toLowerCase();
    if (!["approve", "edit", "reject"].includes(action)) {
      return jsonRes({ detail: "Invalid action" }, 400);
    }
    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    const item = drafts.find((d) => d.id === itemId);
    if (!item) return jsonRes({ detail: "Draft not found" }, 404);

    item.status = action === "edit" ? "edited" : action === "approve" ? "approved" : "rejected";
    item.reviewed_at = new Date().toISOString();
    item.reviewer_notes = payload.notes || `Marked as ${action} by human reviewer`;
    if (payload.edited_linkedin_note != null) item.edited_linkedin_note = payload.edited_linkedin_note.trim();
    if (payload.edited_subject != null) item.edited_subject = payload.edited_subject.trim();
    if (payload.edited_body != null) item.edited_body = payload.edited_body.trim();

    await store.setJSON("drafts", drafts);
    return jsonRes({ status: "success", item_id: itemId, new_status: item.status });
  }

  if (pathname === "/api/export" && method === "GET") {
    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    return jsonRes(buildExport(drafts));
  }

  // 3. Add New Company by URL
  if (pathname === "/api/companies" && method === "POST") {
    const payload = await req.json();
    let rawUrl = (payload.website || "").trim();
    if (!rawUrl) return jsonRes({ detail: "Website URL is required" }, 400);
    if (!/^https?:\/\//i.test(rawUrl)) rawUrl = `https://${rawUrl}`;

    let host = "";
    try {
      host = new URL(rawUrl).hostname.replace(/^www\./, "");
    } catch {
      return jsonRes({ detail: "Invalid website URL" }, 400);
    }
    const inferredName = host.split(".")[0].replace(/[-_]/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
    const companyName = (payload.company_name || "").trim() || inferredName;
    const category = (payload.category || "target").trim();

    const secrets = await getState(store, "secrets", null, {});
    const geminiKey = secrets.GEMINI_API_KEY || Netlify.env.get("GEMINI_API_KEY") || "";
    const appConfig = loadBundledJson("config.json", {});

    const webData = await fetchWebsite(rawUrl);
    const { query, items: newsItems } = await fetchGoogleNews(companyName, rawUrl, webData);
    const draft = await generateDraftWithAI({ companyName, website: rawUrl, category, webData, newsItems, geminiKey, appConfig });

    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    const slug = companyName.toLowerCase().replace(/[^a-z0-9]+/g, "_");
    const record = {
      id: `rev_${drafts.length + 1}_${slug}_${Date.now()}`,
      company_name: companyName,
      website: rawUrl,
      category,
      draft,
      evidence: {
        website_status: webData.status,
        website_title: webData.title,
        website_snippet: (webData.content_snippet || "").slice(0, 300),
        news_query: query,
        news_count: newsItems.length,
        news_items: newsItems,
      },
      status: "pending_review",
      created_at: new Date().toISOString(),
    };

    drafts.unshift(record);
    await store.setJSON("drafts", drafts);
    return jsonRes({ status: "success", item: record });
  }

  // 4. Re-run Pipeline
  if (pathname === "/api/pipeline/run" && method === "POST") {
    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    const secrets = await getState(store, "secrets", null, {});
    const geminiKey = secrets.GEMINI_API_KEY || Netlify.env.get("GEMINI_API_KEY") || "";
    const appConfig = loadBundledJson("config.json", {});

    for (const item of drafts) {
      const webData = await fetchWebsite(item.website);
      const { query, items: newsItems } = await fetchGoogleNews(item.company_name, item.website, webData);
      item.draft = await generateDraftWithAI({
        companyName: item.company_name,
        website: item.website,
        category: item.category || "target",
        webData,
        newsItems,
        geminiKey,
        appConfig,
      });
      item.evidence = {
        website_status: webData.status,
        website_title: webData.title,
        website_snippet: (webData.content_snippet || "").slice(0, 300),
        news_query: query,
        news_count: newsItems.length,
        news_items: newsItems,
      };
    }
    await store.setJSON("drafts", drafts);
    return jsonRes({ status: "success" });
  }

  // 5. Gemini Key Config
  if (pathname === "/api/config/key" && method === "GET") {
    const secrets = await getState(store, "secrets", null, {});
    const key = (secrets.GEMINI_API_KEY || Netlify.env.get("GEMINI_API_KEY") || "").trim();
    if (!key) return jsonRes({ has_key: false, masked_key: "" });
    const masked = key.length > 10 ? `${key.slice(0, 6)}...${key.slice(-4)}` : "***";
    return jsonRes({ has_key: true, masked_key: masked });
  }

  if (pathname === "/api/config/key" && method === "POST") {
    const payload = await req.json();
    const rawKey = (payload.api_key || "").trim();
    if (!rawKey) return jsonRes({ detail: "API key cannot be empty" }, 400);
    const secrets = await getState(store, "secrets", null, {});
    secrets.GEMINI_API_KEY = rawKey;
    await store.setJSON("secrets", secrets);
    const masked = rawKey.length > 10 ? `${rawKey.slice(0, 6)}...${rawKey.slice(-4)}` : "***";
    return jsonRes({ status: "success", masked_key: masked });
  }

  // 6. Integrations & OAuth 2.0
  if (pathname === "/api/config/integrations" && method === "GET") {
    const secrets = await getState(store, "secrets", null, {});
    const tokens = await getState(store, "tokens", null, {});
    const gTok = tokens.google || {};
    const liTok = tokens.linkedin || {};
    const gmailUser = gTok.email || secrets.GMAIL_USER || "";
    const gmailMode = gTok.access_token ? "oauth" : "none";
    return jsonRes({
      gmail_connected: Boolean(gTok.access_token),
      gmail_mode: gmailMode,
      gmail_user: gmailUser,
      linkedin_connected: Boolean(liTok.access_token || secrets.LINKEDIN_PROFILE_URL),
      linkedin_oauth: Boolean(liTok.access_token),
      linkedin_name: liTok.name || "",
      linkedin_profile_url: secrets.LINKEDIN_PROFILE_URL || "",
      google_oauth_configured: Boolean(secrets.GOOGLE_CLIENT_ID || Netlify.env.get("GOOGLE_CLIENT_ID")),
      linkedin_oauth_configured: Boolean(secrets.LINKEDIN_CLIENT_ID || Netlify.env.get("LINKEDIN_CLIENT_ID")),
    });
  }

  if (pathname === "/api/config/oauth-apps" && method === "POST") {
    const payload = await req.json();
    const secrets = await getState(store, "secrets", null, {});
    if (payload.google_client_id) secrets.GOOGLE_CLIENT_ID = payload.google_client_id.trim();
    if (payload.google_client_secret) secrets.GOOGLE_CLIENT_SECRET = payload.google_client_secret.trim();
    if (payload.linkedin_client_id) secrets.LINKEDIN_CLIENT_ID = payload.linkedin_client_id.trim();
    if (payload.linkedin_client_secret) secrets.LINKEDIN_CLIENT_SECRET = payload.linkedin_client_secret.trim();
    await store.setJSON("secrets", secrets);
    return jsonRes({ status: "success" });
  }

  if (pathname === "/api/config/integrations" && method === "POST") {
    const payload = await req.json();
    const secrets = await getState(store, "secrets", null, {});
    if (payload.gmail_user) secrets.GMAIL_USER = payload.gmail_user.trim();
    if (payload.linkedin_profile_url) secrets.LINKEDIN_PROFILE_URL = payload.linkedin_profile_url.trim();
    await store.setJSON("secrets", secrets);
    return jsonRes({ status: "success" });
  }

  if (pathname === "/api/auth/google/login" && method === "GET") {
    const secrets = await getState(store, "secrets", null, {});
    const clientId = secrets.GOOGLE_CLIENT_ID || Netlify.env.get("GOOGLE_CLIENT_ID");
    if (!clientId) return jsonRes({ detail: "GOOGLE_CLIENT_ID not configured" }, 400);
    const redirectUri = `${url.origin}/api/auth/google/callback`;
    const params = new URLSearchParams({
      client_id: clientId,
      redirect_uri: redirectUri,
      response_type: "code",
      scope: "https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/userinfo.email",
      access_type: "offline",
      prompt: "consent",
    });
    return Response.redirect(`https://accounts.google.com/o/oauth2/v2/auth?${params}`, 302);
  }

  if (pathname === "/api/auth/google/callback" && method === "GET") {
    const code = url.searchParams.get("code");
    if (!code) return Response.redirect(`${url.origin}/?oauth_error=missing_code`, 302);
    const secrets = await getState(store, "secrets", null, {});
    const tokRes = await fetch("https://oauth2.googleapis.com/token", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        code,
        client_id: secrets.GOOGLE_CLIENT_ID || Netlify.env.get("GOOGLE_CLIENT_ID") || "",
        client_secret: secrets.GOOGLE_CLIENT_SECRET || Netlify.env.get("GOOGLE_CLIENT_SECRET") || "",
        redirect_uri: `${url.origin}/api/auth/google/callback`,
        grant_type: "authorization_code",
      }),
    });
    if (!tokRes.ok) return Response.redirect(`${url.origin}/?oauth_error=google_failed`, 302);
    const tokData = await tokRes.json();
    const userRes = await fetch("https://www.googleapis.com/oauth2/v2/userinfo", {
      headers: { Authorization: `Bearer ${tokData.access_token}` },
    });
    const userInfo = userRes.ok ? await userRes.json() : {};
    const tokens = await getState(store, "tokens", null, {});
    tokens.google = {
      access_token: tokData.access_token,
      refresh_token: tokData.refresh_token || tokens.google?.refresh_token,
      email: userInfo.email || "",
      connected_at: new Date().toISOString(),
    };
    await store.setJSON("tokens", tokens);
    return Response.redirect(`${url.origin}/?connected=google`, 302);
  }

  if (pathname === "/api/auth/linkedin/login" && method === "GET") {
    const secrets = await getState(store, "secrets", null, {});
    const clientId = secrets.LINKEDIN_CLIENT_ID || Netlify.env.get("LINKEDIN_CLIENT_ID");
    if (!clientId) return jsonRes({ detail: "LINKEDIN_CLIENT_ID not configured" }, 400);
    const redirectUri = `${url.origin}/api/auth/linkedin/callback`;
    const params = new URLSearchParams({
      response_type: "code",
      client_id: clientId,
      redirect_uri: redirectUri,
      scope: "openid profile email w_member_social",
    });
    return Response.redirect(`https://www.linkedin.com/oauth/v2/authorization?${params}`, 302);
  }

  if (pathname === "/api/auth/linkedin/callback" && method === "GET") {
    const code = url.searchParams.get("code");
    if (!code) return Response.redirect(`${url.origin}/?oauth_error=missing_code`, 302);
    const secrets = await getState(store, "secrets", null, {});
    const tokRes = await fetch("https://www.linkedin.com/oauth/v2/accessToken", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        code,
        redirect_uri: `${url.origin}/api/auth/linkedin/callback`,
        client_id: secrets.LINKEDIN_CLIENT_ID || Netlify.env.get("LINKEDIN_CLIENT_ID") || "",
        client_secret: secrets.LINKEDIN_CLIENT_SECRET || Netlify.env.get("LINKEDIN_CLIENT_SECRET") || "",
      }),
    });
    if (!tokRes.ok) return Response.redirect(`${url.origin}/?oauth_error=linkedin_failed`, 302);
    const tokData = await tokRes.json();
    const infoRes = await fetch("https://api.linkedin.com/v2/userinfo", {
      headers: { Authorization: `Bearer ${tokData.access_token}` },
    });
    const info = infoRes.ok ? await infoRes.json() : {};
    const tokens = await getState(store, "tokens", null, {});
    tokens.linkedin = {
      access_token: tokData.access_token,
      sub: info.sub || "",
      name: info.name || "LinkedIn User",
      connected_at: new Date().toISOString(),
    };
    await store.setJSON("tokens", tokens);
    return Response.redirect(`${url.origin}/?connected=linkedin`, 302);
  }

  if (pathname.startsWith("/api/auth/") && pathname.endsWith("/disconnect") && method === "POST") {
    const provider = pathname.split("/")[3];
    const tokens = await getState(store, "tokens", null, {});
    delete tokens[provider];
    await store.setJSON("tokens", tokens);
    return jsonRes({ status: "success" });
  }

  // 7. Send Gmail (via Google OAuth REST API)
  if (pathname.startsWith("/api/send/gmail/") && method === "POST") {
    const itemId = decodeURIComponent(pathname.replace("/api/send/gmail/", ""));
    const payload = await req.json();
    const recipient = (payload.recipient_email || "").trim();
    if (!recipient || !recipient.includes("@")) return jsonRes({ detail: "Valid recipient email required" }, 400);

    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    const item = drafts.find((d) => d.id === itemId);
    if (!item) return jsonRes({ detail: "Draft not found" }, 404);
    if (!["approved", "edited"].includes(item.status)) {
      return jsonRes({ detail: "Approve this draft before sending" }, 403);
    }

    const tokens = await getState(store, "tokens", null, {});
    const gTok = tokens.google || {};
    if (!gTok.access_token) {
      return jsonRes({ detail: "Connect Google (Gmail) via OAuth in the Accounts panel to send emails from Netlify." }, 400);
    }

    const subject = (payload.subject || item.edited_subject || item.draft.email_draft.subject).trim();
    const body = (payload.body || item.edited_body || item.draft.email_draft.body).trim();
    const rawMime = `To: ${recipient}\r\nSubject: ${subject}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n${body}`;
    const rawB64 = Buffer.from(rawMime).toString("base64url");

    const sendRes = await fetch("https://gmail.googleapis.com/gmail/v1/users/me/messages/send", {
      method: "POST",
      headers: { Authorization: `Bearer ${gTok.access_token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ raw: rawB64 }),
    });
    if (!sendRes.ok) {
      const errTxt = await sendRes.text();
      return jsonRes({ detail: `Gmail API error: ${errTxt.slice(0, 200)}` }, sendRes.status);
    }

    item.gmail_sent_at = new Date().toISOString();
    item.gmail_recipient = recipient;
    await store.setJSON("drafts", drafts);
    return jsonRes({ status: "success", sent_at: item.gmail_sent_at, recipient });
  }

  // 8. Publish LinkedIn Post & Dispatch Tracking
  if (pathname === "/api/linkedin/post" && method === "POST") {
    const payload = await req.json();
    const text = (payload.text || "").trim();
    if (!text) return jsonRes({ detail: "Post text cannot be empty" }, 400);
    const tokens = await getState(store, "tokens", null, {});
    const liTok = tokens.linkedin || {};
    if (!liTok.access_token || !liTok.sub) {
      return jsonRes({ detail: "Connect LinkedIn via OAuth first." }, 400);
    }

    const postRes = await fetch("https://api.linkedin.com/v2/ugcPosts", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${liTok.access_token}`,
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        author: `urn:li:person:${liTok.sub}`,
        lifecycleState: "PUBLISHED",
        specificContent: {
          "com.linkedin.ugc.ShareContent": {
            shareCommentary: { text },
            shareMediaCategory: "NONE",
          },
        },
        visibility: { "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC" },
      }),
    });
    if (!postRes.ok) {
      const errTxt = await postRes.text();
      return jsonRes({ detail: `LinkedIn API error: ${errTxt.slice(0, 200)}` }, postRes.status);
    }

    const postedAt = new Date().toISOString();
    if (payload.item_id) {
      const drafts = await getState(store, "drafts", "output/drafts.json", []);
      const item = drafts.find((d) => d.id === payload.item_id);
      if (item) {
        item.linkedin_post_published_at = postedAt;
        await store.setJSON("drafts", drafts);
      }
    }
    return jsonRes({ status: "success", posted_at: postedAt });
  }

  if (pathname.startsWith("/api/send/linkedin/") && method === "POST") {
    const itemId = decodeURIComponent(pathname.replace("/api/send/linkedin/", ""));
    const drafts = await getState(store, "drafts", "output/drafts.json", []);
    const item = drafts.find((d) => d.id === itemId);
    if (!item) return jsonRes({ detail: "Draft not found" }, 404);
    item.linkedin_sent_at = new Date().toISOString();
    await store.setJSON("drafts", drafts);
    return jsonRes({ status: "success", sent_at: item.linkedin_sent_at });
  }

  return jsonRes({ detail: `Route not found: ${method} ${pathname}` }, 404);
};
