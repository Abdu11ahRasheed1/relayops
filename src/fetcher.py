"""Public intelligence gatherer: Resilient website scraping and Google News RSS ingestion."""

import re
import urllib.parse
import xml.etree.ElementTree as ET
from typing import List, Optional
import httpx
from bs4 import BeautifulSoup

from src.models import CompanyEvidence, WebsiteEvidence, NewsItem, CompanyTarget


class IntelligenceFetcher:
    """Fetches public information from company websites and Google News RSS."""

    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }

    def fetch_website(self, url: str) -> WebsiteEvidence:
        """Safely fetches and parses the company homepage. Never crashes on network/HTTP errors."""
        target_url = url.strip()
        if not target_url.startswith(("http://", "https://")):
            target_url = f"https://{target_url}"

        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=True, verify=False) as client:
                resp = client.get(target_url, headers=self.headers)
                status_code = resp.status_code

                if status_code >= 400:
                    return WebsiteEvidence(
                        url=target_url,
                        status="failed",
                        status_code=status_code,
                        error_reason=f"HTTP Error {status_code}: {resp.reason_phrase}",
                    )

                soup = BeautifulSoup(resp.text, "html.parser")

                # Remove script, style, nav, footer tags to isolate core value prop
                for tag in soup(["script", "style", "noscript", "svg"]):
                    tag.decompose()

                title = soup.title.string.strip() if soup.title and soup.title.string else None

                # Meta description
                meta_desc = None
                desc_tag = soup.find("meta", attrs={"name": re.compile(r"description", re.I)}) or \
                           soup.find("meta", attrs={"property": re.compile(r"og:description", re.I)})
                if desc_tag and desc_tag.get("content"):
                    meta_desc = desc_tag["content"].strip()

                # Extract headings
                headings = []
                for h in soup.find_all(["h1", "h2", "h3"])[:8]:
                    text = h.get_text(separator=" ", strip=True)
                    if text and len(text) > 4:
                        headings.append(text)

                # Extract main paragraphs
                paragraphs = []
                for p in soup.find_all("p"):
                    text = p.get_text(separator=" ", strip=True)
                    if len(text) > 25 and not any(skip in text.lower() for skip in ["cookie", "privacy policy", "terms"]):
                        paragraphs.append(text)

                combined_content = ""
                if headings:
                    combined_content += "Key Headings:\n" + "\n".join(f"- {h}" for h in headings) + "\n\n"
                if paragraphs:
                    combined_content += "Content:\n" + "\n".join(paragraphs[:10])

                # Truncate content to safe context length (~3500 chars)
                trimmed_content = combined_content[:3500].strip()

                return WebsiteEvidence(
                    url=str(resp.url),
                    status="success",
                    status_code=status_code,
                    title=title,
                    description=meta_desc,
                    content_snippet=trimmed_content,
                )

        except httpx.TimeoutException:
            return WebsiteEvidence(
                url=target_url,
                status="failed",
                error_reason=f"Connection timed out after {self.timeout}s",
            )
        except Exception as e:
            return WebsiteEvidence(
                url=target_url,
                status="failed",
                error_reason=f"Scraping failed: {type(e).__name__} ({str(e)})",
            )

    def build_disambiguated_news_query(self, company_name: str, website: str, website_data: WebsiteEvidence) -> str:
        """Constructs an exact-phrase query with contextual disambiguation terms to avoid unrelated news."""
        domain = urllib.parse.urlparse(website).netloc.replace("www.", "")
        clean_name = company_name.strip()

        # If we have title or description keywords, use them for disambiguation
        keywords = []
        text_corpus = f"{website_data.title or ''} {website_data.description or ''}".lower()

        # Check for common tech / business verticals
        verticals = [
            ("fintech", "fintech"),
            ("banking", "banking"),
            ("startup", "startup"),
            ("ecommerce", "ecommerce"),
            ("scheduling", "scheduling"),
            ("calendar", "calendar"),
            ("software", "software"),
            ("platform", "platform"),
            ("ai", "AI"),
            ("cloud", "cloud"),
        ]
        for term, label in verticals:
            if term in text_corpus:
                keywords.append(label)

        # Build disambiguation query
        # Format: "CompanyName" (domain OR keyword1 OR keyword2)
        if keywords:
            context_clause = " OR ".join([f'"{domain}"'] + keywords[:3])
            query = f'"{clean_name}" ({context_clause})'
        else:
            query = f'"{clean_name}" ("{domain}" OR software OR technology OR company)'

        return query

    def fetch_google_news(self, query: str, max_items: int = 5) -> List[NewsItem]:
        """Fetches and parses Google News RSS for the target query."""
        encoded_query = urllib.parse.quote_plus(query)
        rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-US&gl=US&ceid=US:en"

        news_items: List[NewsItem] = []
        try:
            with httpx.Client(timeout=self.timeout, follow_redirects=True) as client:
                resp = client.get(rss_url, headers=self.headers)
                if resp.status_code != 200:
                    return []

                # Parse RSS XML
                root = ET.fromstring(resp.content)
                channel = root.find("channel")
                if channel is None:
                    return []

                for item in channel.findall("item")[:max_items]:
                    title = item.findtext("title", default="").strip()
                    link = item.findtext("link", default="").strip()
                    pub_date = item.findtext("pubDate", default="").strip()
                    source = item.findtext("source", default="").strip()

                    if title:
                        news_items.append(
                            NewsItem(
                                title=title,
                                link=link,
                                published=pub_date,
                                source=source or "Google News",
                                is_relevant=True,
                            )
                        )

        except Exception as e:
            # Google News RSS failure is non-fatal: return empty list
            print(f"[WARN] News fetch for query '{query}' failed: {e}")
            return []

        return news_items

    def collect_company_evidence(self, target: CompanyTarget) -> CompanyEvidence:
        """Gathers both website data and relevant news items for a single target."""
        print(f"[INFO] Fetching website for: {target.company_name} ({target.website})...")
        website_data = self.fetch_website(target.website)

        news_query = self.build_disambiguated_news_query(target.company_name, target.website, website_data)
        print(f"[INFO] Querying Google News RSS with: {news_query}")
        news_items = self.fetch_google_news(news_query, max_items=4)
        print(f"[INFO] Found {len(news_items)} news items for {target.company_name}")

        return CompanyEvidence(
            company_name=target.company_name,
            website=target.website,
            category=target.category,
            website_data=website_data,
            news_items=news_items,
            query_used_for_news=news_query,
        )
