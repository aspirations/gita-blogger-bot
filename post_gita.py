import json
import os
import re
import subprocess
import sys

# Load .env file for local development (ignored in git)
_env_path = os.path.join(os.path.dirname(__file__), ".env")
if os.path.exists(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())

from google import genai
import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/blogger"]

# Bhagavad Gita chapter verse counts (18 chapters, 700 total verses)
CHAPTER_VERSE_COUNTS = [47, 72, 43, 42, 29, 47, 30, 28, 34, 42,
                        55, 20, 35, 27, 20, 24, 28, 78]


def load_tracker():
    with open("verse_tracker.json") as f:
        return json.load(f)


def save_tracker(data):
    with open("verse_tracker.json", "w") as f:
        json.dump(data, f, indent=2)


def next_verse(tracker):
    ch, v = tracker["chapter"], tracker["verse"]
    max_v = CHAPTER_VERSE_COUNTS[ch - 1]
    if v < max_v:
        return ch, v + 1
    elif ch < 18:
        return ch + 1, 1
    else:
        return 1, 1  # loop back after all 700 verses


def load_gita_verse(chapter, verse):
    with open("gita.json", encoding="utf-8-sig") as f:
        gita = json.load(f)
    # Flat list of verse objects (gita/gita repo format)
    for v_obj in gita:
        if v_obj.get("chapter_number") == chapter and v_obj.get("verse_number") == verse:
            return v_obj
    raise ValueError(f"Verse {chapter}.{verse} not found in gita.json")


def generate_content_with_gemini(chapter, verse, verse_data):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options={"api_version": "v1beta"})

    shloka = verse_data.get("text", "")
    translation = verse_data.get("word_meanings", verse_data.get("transliteration", ""))

    prompt = f"""You are a spiritual blog writer. Bhagavad Gita Chapter {chapter}, Verse {verse}:
Sanskrit: {shloka}
Translation: {translation}

Return ONLY valid JSON (no markdown code blocks, no extra text) with these exact keys:
- "title": SEO blog title string (e.g. "Bhagavad Gita {chapter}.{verse}: Deep Insight into...")
- "search_description": 150-160 character SEO meta description summarising the verse and its lesson
- "image_keyword": 2-3 words for Unsplash image search (e.g. "krishna flute meditation")
- "labels": list of 3-5 Blogger labels as strings
- "html_body": full HTML blog content (NO html/body/head tags, just inner content)

The html_body must follow this structure exactly:
<div class="gita-post" style="font-family: Georgia, serif; color: #333; line-height: 1.8;">
  <div class="shloka-box" style="background: #f9f3e8; border-left: 4px solid #c8a84b; padding: 20px; margin: 20px 0; border-radius: 4px;">
    <h3 style="color: #8B4513; margin-top: 0;">Sanskrit Shloka</h3>
    <p class="sanskrit" style="font-size: 1.1em; font-style: italic;">{shloka}</p>
    <p class="transliteration" style="color: #666;">[Write the roman transliteration here]</p>
  </div>
  <h2 style="color: #8B4513; border-bottom: 2px solid #c8a84b; padding-bottom: 8px;">Word by Word Meaning</h2>
  <p>[Provide word-by-word meaning]</p>
  <h2 style="color: #8B4513; border-bottom: 2px solid #c8a84b; padding-bottom: 8px;">Deep Explanation</h2>
  <p>[Write 200+ word explanation of this verse]</p>
  <h2 style="color: #8B4513; border-bottom: 2px solid #c8a84b; padding-bottom: 8px;">Modern Life Application</h2>
  <p>[How this verse applies to everyday modern life]</p>
  <h2 style="color: #8B4513; border-bottom: 2px solid #c8a84b; padding-bottom: 8px;">Reflection</h2>
  <p>[A closing spiritual thought or meditation prompt]</p>
</div>"""

    for attempt in range(3):
        response = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt)
        raw = response.text.strip()

        # Strip markdown code fences if present
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)

        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            if attempt < 2:
                print(f"Gemini returned invalid JSON (attempt {attempt + 1}), retrying... ({e})")
            else:
                raise


IMAGE_HISTORY_FILE = "image_history.json"
IMAGE_HISTORY_LIMIT = 10  # keep last 10 to avoid repeats for 6+ posts


def load_image_history():
    if os.path.exists(IMAGE_HISTORY_FILE):
        with open(IMAGE_HISTORY_FILE) as f:
            return json.load(f).get("recent_images", [])
    return []


def save_image_history(history):
    with open(IMAGE_HISTORY_FILE, "w") as f:
        json.dump({"recent_images": history[-IMAGE_HISTORY_LIMIT:]}, f, indent=2)


def fetch_image(keyword):
    """Try Unsplash first, then Pixabay. Skips URLs used in last 10 posts."""
    unsplash_key = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
    pixabay_key = os.environ.get("PIXABAY_API_KEY", "").strip()
    recent = load_image_history()

    def _pick_fresh(candidates):
        for url in candidates:
            if url and url not in recent:
                return url
        # all candidates are repeats — return least-recently-used
        for url in candidates:
            if url:
                return url
        return ""

    if unsplash_key:
        try:
            # fetch more results so we have candidates to pick a fresh one from
            r = requests.get(
                f"https://api.unsplash.com/search/photos?query={keyword}&orientation=landscape&per_page=10",
                headers={"Authorization": f"Client-ID {unsplash_key}"},
                timeout=10,
            )
            r.raise_for_status()
            results = r.json().get("results", [])
            candidates = [item["urls"]["regular"] for item in results]
            url = _pick_fresh(candidates)
            if url:
                return url
            # fallback keyword
            r2 = requests.get(
                "https://api.unsplash.com/search/photos?query=meditation+spiritual&orientation=landscape&per_page=10",
                headers={"Authorization": f"Client-ID {unsplash_key}"},
                timeout=10,
            )
            r2.raise_for_status()
            results2 = r2.json().get("results", [])
            candidates2 = [item["urls"]["regular"] for item in results2]
            url2 = _pick_fresh(candidates2)
            if url2:
                return url2
        except Exception as e:
            print(f"Unsplash fetch failed: {e}")

    if pixabay_key:
        try:
            r = requests.get(
                f"https://pixabay.com/api/?key={pixabay_key}&q={keyword}&image_type=photo&orientation=horizontal&per_page=10&safesearch=true",
                timeout=10,
            )
            r.raise_for_status()
            hits = r.json().get("hits", [])
            candidates = [h.get("webformatURL", h.get("largeImageURL", "")) for h in hits]
            url = _pick_fresh(candidates)
            if url:
                return url
            r2 = requests.get(
                f"https://pixabay.com/api/?key={pixabay_key}&q=meditation+spiritual&image_type=photo&orientation=horizontal&per_page=10&safesearch=true",
                timeout=10,
            )
            r2.raise_for_status()
            hits2 = r2.json().get("hits", [])
            candidates2 = [h.get("webformatURL", h.get("largeImageURL", "")) for h in hits2]
            url2 = _pick_fresh(candidates2)
            if url2:
                return url2
        except Exception as e:
            print(f"Pixabay fetch failed: {e}")

    print("No image API key set — posting without image.")
    return ""


def build_full_html(image_url, title, chapter, verse, html_body):
    img_tag = ""
    photo_credit = ""
    if image_url:
        img_tag = f'<img src="{image_url}" alt="{title}" style="width:100%; max-height:450px; object-fit:cover; border-radius:8px; margin-bottom:20px;">'
        photo_credit = 'Photo via <a href="https://unsplash.com" target="_blank" style="color:#888;">Unsplash</a> / <a href="https://pixabay.com" target="_blank" style="color:#888;">Pixabay</a> · '

    return f"""<div style="font-family: Georgia, serif; max-width: 800px; margin: auto; padding: 10px;">
  {img_tag}
  <p style="color:#888; font-size:14px; margin-bottom:16px;">📖 Bhagavad Gita · Chapter {chapter}, Verse {verse}</p>
  {html_body}
  <hr style="border: none; border-top: 1px solid #ddd; margin: 30px 0;">
  <p style="color:#888; font-size:13px; text-align:center;">
    {photo_credit}Posted as part of the daily Bhagavad Gita series.
  </p>
</div>"""


def get_blogger_service():
    token_json = os.environ.get("BLOGGER_TOKEN", "")
    # Fall back to local token.json for local dev runs
    if not token_json:
        local_token = os.path.join(os.path.dirname(__file__), "token.json")
        if os.path.exists(local_token):
            with open(local_token) as f:
                token_json = f.read()
    if not token_json:
        raise RuntimeError("BLOGGER_TOKEN env var not set and token.json not found")
    creds = Credentials.from_authorized_user_info(json.loads(token_json), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return build("blogger", "v3", credentials=creds)


def post_to_blogger(service, blog_id, title, content, labels, search_description="", image_url=""):
    body = {
        "kind": "blogger#post",
        "title": title,
        "content": content,
        "labels": labels,
    }
    if search_description:
        body["customMetaDescription"] = search_description[:150]
    if image_url:
        body["images"] = [{"url": image_url}]
    post = service.posts().insert(blogId=blog_id, body=body, isDraft=False).execute()
    post_id = post.get("id")
    post_url = post.get("url", post_id or "unknown")
    # Use update (PUT) after insert so customMetaDescription registers in the
    # Blogger editor UI — patch (PATCH) silently fails for this field.
    if search_description and post_id:
        try:
            update_body = {
                "kind": "blogger#post",
                "id": post_id,
                "title": post.get("title", title),
                "content": post.get("content", content),
                "labels": post.get("labels", labels),
                "customMetaDescription": search_description[:150],
            }
            if image_url:
                update_body["images"] = [{"url": image_url}]
            service.posts().update(
                blogId=blog_id,
                postId=post_id,
                body=update_body,
            ).execute()
            print("Search description set via update.")
        except Exception as e:
            print(f"Search description update failed: {e}")
    return post_url


def send_telegram_notification(title, chapter, verse, post_url, image_url=""):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram not configured — skipping notification.")
        return
    caption = (
        f"📖 *Bhagavad Gita {chapter}.{verse} Published!*\n\n"
        f"*{title}*\n\n"
        f"[Read the post]({post_url})"
    )
    try:
        if image_url:
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendPhoto",
                json={
                    "chat_id": chat_id,
                    "photo": image_url,
                    "caption": caption[:1024],
                    "parse_mode": "Markdown",
                },
                timeout=10,
            )
        else:
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": caption,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": False,
                },
                timeout=10,
            )
        r.raise_for_status()
        print("Telegram notification sent.")
    except Exception as e:
        print(f"Telegram notification failed: {e}")


def main():
    tracker = load_tracker()
    chapter, verse = tracker["chapter"], tracker["verse"]
    print(f"Posting: Chapter {chapter}, Verse {verse}")

    verse_data = load_gita_verse(chapter, verse)

    print("Generating content with Gemini...")
    ai_data = generate_content_with_gemini(chapter, verse, verse_data)

    title = ai_data["title"]
    search_description = ai_data.get("search_description", "")
    image_keyword = ai_data.get("image_keyword", "krishna meditation spiritual")
    labels = ai_data.get("labels", [f"Chapter {chapter}", "Bhagavad Gita", "Spirituality"])
    if "Bhagavad-Gita" not in labels:
        labels.append("Bhagavad-Gita")
    html_body = ai_data["html_body"]

    print(f"Fetching image for: {image_keyword}")
    image_url = fetch_image(image_keyword)

    full_html = build_full_html(image_url, title, chapter, verse, html_body)

    print("Posting to Blogger as draft...")
    blog_id = os.environ["BLOG_ID"]
    service = get_blogger_service()
    post_url = post_to_blogger(service, blog_id, title, full_html, labels, search_description, image_url)

    print(f"Post published: {post_url}")

    send_telegram_notification(title, chapter, verse, post_url, image_url)

    # Record used image URL so future posts skip it
    if image_url:
        history = load_image_history()
        history.append(image_url)
        save_image_history(history)
        print(f"Image history updated ({len(history)} entries).")

    # Advance tracker to next verse
    next_ch, next_v = next_verse(tracker)
    save_tracker({"chapter": next_ch, "verse": next_v})
    print(f"Tracker updated to Chapter {next_ch}, Verse {next_v}")


if __name__ == "__main__":
    main()
