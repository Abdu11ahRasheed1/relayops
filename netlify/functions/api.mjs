import fs from "node:fs";
import path from "node:path";

const TMP_DRAFTS = "/tmp/drafts.json";
const TMP_EXPORT = "/tmp/reviewed_export.json";
const TMP_KEY = "/tmp/gemini_key.txt";

function readBundledJson(relPath, fallback = []) {
  try {
    const full = path.join(process.cwd(), relPath);
    if (fs.existsSync(full)) {
      return JSON.parse(fs.readFileSync(full, "utf-8"));
    }
  } catch (e) {
    console.warn("Failed reading bundled", relPath, e);
  }
  return fallback;
}

function loadDrafts() {
  if (fs.existsSync(TMP_DRAFTS)) {
    try {
      return JSON.parse(fs.readFileSync(TMP_DRAFTS, "utf-8"));
    } catch {}
  }
  return readBundledJson("output/drafts.json", []);
}

function saveDrafts(drafts) {
  fs.writeFileSync(TMP_DRAFTS, JSON.stringify(drafts, null, 2), "utf-8");
}

function syncExport(drafts) {
  const exported = [];
  for (const item of drafts) {
    const status = item.status || "pending_review";
    if (["approved", "edited", "rejected"].includes(status)) {
      const d = item.draft;
      exported.push({
        id: item.id,
        company_name: item.company_name,
        website: item.website,
        category: item.category || null,
        review_decision: {
          status,
          ready_to_send: status === "approved" || status === "edited",
          reviewed_at: item.reviewed_at || new Date().toISOString(),
          reviewer_notes: item.reviewer_notes || "Reviewed via Human Gate UI",
        },
        final_outreach_assets: {
          research_brief: [
            d.research_brief.line_1_overview,
            d.research_brief.line_2_pain_point,
            d.research_brief.line_3_buying_trigger,
          ],
          fit_score: d.fit_score.score,
          fit_score_reason: d.fit_score.one_line_reason,
          linkedin_note: item.edited_linkedin_note ?? d.linkedin_note,
          email_subject: item.edited_subject ?? d.email_draft.subject,
          email_body: item.edited_body ?? d.email_draft.body,
        },
        grounding_evidence: item.evidence || {},
      });
    }
  }
  fs.writeFileSync(TMP_EXPORT, JSON.stringify(exported, null, 2), "utf-8");
  return exported;
}

function getGeminiKey() {
  if (fs.existsSync(TMP_KEY)) {
    const k = fs.readFileSync(TMP_KEY, "utf-8").trim();
    if (k) return k;
  }
  return (process.env.GEMINI_API_KEY || "").trim();
}

function maskKey(key) {
  if (!key) return "";
  return key.length > 10 ? `${key.slice(0, 6)}...${key.slice(-4)}` : "***";
}

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    },
  });
}

async function fetchWebsiteQuick(url) {
  try {
    const target = url.startsWith("http") ? url : `https://${url}`;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    const res = await fetch(target, {
      signal: controller.signal,
      headers: { "User-Agent": "Mozilla/5.0 (compatible; RelayOpsBot/1.0)" },
    });
    clearTimeout(timer);
    if (!res.ok) return { status: "failed", error_reason: `HTTP ${res.status}` };
    const html = await res.text();
    const titleMatch = html.match(/<title[^>]*>([^<]+)<\/title>/i);
    const descMatch = html.match(/<meta[^>]+name=["']description["'][^>]+content=["']([^"']+)["']/i);
    return {
      status: "success",
      title: titleMatch ? titleMatch[1].trim() : "",
      description: descMatch ? descMatch[1].trim() : "",
    };
  } catch (e) {
    return { status: "failed", error_reason: e.message || "Timeout/Fetch error" };
  }
}

async function fetchGoogleNewsQuick(companyName, website) {
  try {
    let domain = "";
    try {
      domain = new URL(website.startsWith("http") ? website : `https://${website}`).hostname.replace(/^www\./, "");
    } catch {}
    const query = `"${companyName}" ("${domain}" OR software OR startup OR platform)`;
    const rssUrl = `https://news.google.com/rss/search?q=${encodeURIComponent(query)}&hl=en-US&gl=US&ceid=US:en`;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    const res = await fetch(rssUrl, { signal: controller.signal });
    clearTimeout(timer);
    if (!res.ok) return { query, items: [] };
    const xml = await res.text();
    const items = [];
    const itemRegex = /<item>([\s\S]*?)<\/item>/g;
    let m;
    while ((m = itemRegex.exec(xml)) !== null && items.length < 4) {
      const block = m[1];
      const title = (block.match(/<title>([\s\S]*?)<\/title>/) || [])[1]?.replace(/<!\[CDATA\[|\]\]>/g, "").trim() || "";
      const link = (block.match(/<link>([\s\S]*?)<\/link>/) || [])[1]?.trim() || "";
      const pubDate = (block.match(/<pubDate>([\s\S]*?)<\/pubDate>/) || [])[1]?.trim() || "";
      const source = (block.match(/<source[^>]*>([\s\S]*?)<\/source>/) || [])[1]?.trim() || "Google News";
      if (title) items.push({ title, link, published: pubDate, source, is_relevant: true });
    }
    return { query, items };
  } catch {
    return { query: companyName, items: [] };
  }
}

async function generateWithGemini(apiKey, config, target, webData, newsData) {
  const url = `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key=${apiKey}`;
  const prompt = `You are ${config.seller.founder_name} at ${config.seller.agency_name}.
Value Prop: ${config.seller.value_proposition}
ICP: ${config.ideal_client_profile.target_industry} (${config.ideal_client_profile.target_headcount})
Tone: ${config.tone_guidelines.style}. Banned: ${config.tone_guidelines.banned_phrases.join(", ")}.

Target: ${target.company_name} (${target.website}, category: ${target.category})
Website: ${webData.status} - ${webData.title || ""} - ${webData.description || ""}
News: ${newsData.items.map((n) => n.title).join(" | ") || "None"}

Return ONLY valid JSON:
{
  "research_brief": {
    "line_1_overview": "1 sentence overview",
    "line_2_pain_point": "1 likely operational bottleneck",
    "line_3_buying_trigger": "1 verified buying trigger"
  },
  "fit_score": { "score": 85, "one_line_reason": "1 sentence reason" },
  "linkedin_note": "Under 300 chars",
  "email_draft": { "subject": "short subject", "body": "3-4 sentence cold email" },
  "evidence_cited": ["fact 1"],
  "confidence": "high",
  "warnings": []
}`;

  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      contents: [{ role: "user", parts: [{ text: prompt }] }],
      generationConfig: { response_mime_type: "application/json", temperature: 0.2 },
    }),
  });
  if (!res.ok) throw new Error(`Gemini HTTP ${res.status}`);
  const data = await res.json();
  const text = data.candidates?.[0]?.content?.parts?.[0]?.text || "";
  const parsed = JSON.parse(text);
  if (parsed.linkedin_note && parsed.linkedin_note.length > 300) {
    parsed.linkedin_note = parsed.linkedin_note.slice(0, 297).trimEnd() + "...";
  }
  return parsed;
}

export default async (req, context) => {
  if (req.method === "OPTIONS") {
    return jsonResponse({ ok: true }, 200);
  }

  const url = new URL(req.url);
  // Normalize path whether called as /.netlify/functions/api/... or /api/...
  const route = url.pathname
    .replace(/^\/\.netlify\/functions\/api/, "")
    .replace(/^\/api/, "") || "/";

  if (req.method === "GET" && route === "/drafts") {
    return jsonResponse(loadDrafts());
  }

  if (req.method === "GET" && route === "/export") {
    if (fs.existsSync(TMP_EXPORT)) {
      return jsonResponse(JSON.parse(fs.readFileSync(TMP_EXPORT, "utf-8")));
    }
    return jsonResponse(readBundledJson("output/reviewed_export.json", []));
  }

  if (req.method === "GET" && route === "/config/key") {
    const key = getGeminiKey();
    return jsonResponse({ has_key: Boolean(key), masked_key: maskKey(key) });
  }

  if (req.method === "POST" && route === "/config/key") {
    const body = await req.json();
    const rawKey = (body.api_key || "").trim();
    if (!rawKey) return jsonResponse({ detail: "API key cannot be empty." }, 400);
    fs.writeFileSync(TMP_KEY, rawKey, "utf-8");
    return jsonResponse({
      status: "success",
      message: "Gemini API key saved.",
      masked_key: maskKey(rawKey),
    });
  }

  if (req.method === "POST" && route.startsWith("/review/")) {
    const itemId = route.replace("/review/", "");
    const payload = await req.json();
    const action = (payload.action || "").toLowerCase();
    if (!["approve", "edit", "reject"].includes(action)) {
      return jsonResponse({ detail: "Invalid action." }, 400);
    }

    const drafts = loadDrafts();
    const target = drafts.find((d) => d.id === itemId);
    if (!target) return jsonResponse({ detail: `Draft '${itemId}' not found.` }, 404);

    target.status = action === "edit" ? "edited" : action === "approve" ? "approved" : "rejected";
    target.reviewed_at = new Date().toISOString();
    target.reviewer_notes = payload.notes || `Marked as ${action} by human reviewer`;
    if (payload.edited_linkedin_note != null) target.edited_linkedin_note = payload.edited_linkedin_note.trim();
    if (payload.edited_subject != null) target.edited_subject = payload.edited_subject.trim();
    if (payload.edited_body != null) target.edited_body = payload.edited_body.trim();

    saveDrafts(drafts);
    const exported = syncExport(drafts);
    return jsonResponse({
      status: "success",
      item_id: itemId,
      new_status: target.status,
      total_reviewed: exported.length,
    });
  }

  if (req.method === "POST" && route === "/pipeline/run") {
    const config = readBundledJson("config.json", {});
    const targets = readBundledJson("targets.json", []);
    const existing = loadDrafts();
    const apiKey = getGeminiKey();

    const updated = await Promise.all(
      targets.map(async (t, idx) => {
        const id = `rev_${idx + 1}_${t.company_name.toLowerCase().replace(/\s+/g, "_")}`;
        const prev = existing.find((e) => e.id === id);
        const [webData, newsData] = await Promise.all([
          fetchWebsiteQuick(t.website),
          fetchGoogleNewsQuick(t.company_name, t.website),
        ]);

        let draft = prev?.draft;
        if (apiKey) {
          try {
            const ai = await generateWithGemini(apiKey, config, t, webData, newsData);
            draft = {
              company_name: t.company_name,
              website: t.website,
              category: t.category,
              ...ai,
            };
          } catch (e) {
            console.warn("Gemini failed, keeping fallback draft:", e.message);
          }
        }

        return {
          id,
          company_name: t.company_name,
          website: t.website,
          category: t.category,
          draft,
          evidence: {
            website_status: webData.status,
            website_title: webData.title || null,
            news_query: newsData.query,
            news_count: newsData.items.length,
            news_items: newsData.items,
          },
          status: "pending_review",
          created_at: new Date().toISOString(),
        };
      })
    );

    saveDrafts(updated);
    return jsonResponse({ status: "success", message: "Pipeline completed.", count: updated.length });
  }

  return jsonResponse({ detail: "Not found", route }, 404);
};
