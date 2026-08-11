import re
import json
import requests
from urllib.parse import urlparse
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import yt_dlp

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 11; Mobile) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Referer": "https://google.com"
}

def is_eporner_url(url):
    try:
        domain = urlparse(url).netloc.lower()
        if domain.startswith("www."):
            domain = domain[4:]
        return "eporner" in domain
    except:
        return False

def get_session():
    session = requests.Session()
    session.headers.update(HEADERS)
    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"]
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    return session

def clean_url(link):
    return (
        link.replace("\\/", "/")
        .replace("\\u002F", "/")
        .replace("&amp;", "&")
        .replace("\\", "")
    )

def extract_eporner(url, session):
    data = {"title": "Unknown", "thumbnail": None, "qualities": {}}

    # Timeout set to 8s to prevent Netlify's hard 10s timeout crash
    r = session.get(url, timeout=8)
    r.raise_for_status()
    html = r.text

    m_title = re.search(r'(?<=<title>).*?(?=</title>)', html, re.I | re.S)
    if m_title:
        data["title"] = m_title.group(0).strip()

    m_thumb = re.search(r'https://static[^"\']+\.jpg', html)
    if m_thumb:
        data["thumbnail"] = clean_url(m_thumb.group(0))

    # Regex to find available mp4 links
    for link in re.findall(r'https://[^"\']+[0-9]{3,4}p[^"\']+\.mp4[^"\']*', html):
        link = clean_url(link)
        q = re.search(r'([0-9]{3,4}p)', link)
        if q:
            data["qualities"][q.group(1)] = link

    # Fallback to yt-dlp Python Module (Subprocess is not compatible with Netlify)
    if not data["qualities"]:
        try:
            ydl_opts = {
                'quiet': True, 
                'no_warnings': True, 
                'skip_download': True, 
                'no_playlist': True
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                formats = info.get("formats", [])

                for f in formats:
                    v_url = f.get("url")
                    height = f.get("height")
                    if v_url and height:
                        data["qualities"][f"{height}p"] = v_url
        except Exception as e:
            print(f"yt-dlp fallback error: {e}")
            pass

    return data

def handler(event, context):
    # Enable CORS
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Content-Type": "application/json"
    }

    # Handle CORS Preflight request
    if event.get("httpMethod") == "OPTIONS":
        return {"statusCode": 200, "headers": headers, "body": ""}

    url = None

    # Handle GET request (e.g. ?url=...)
    if event.get("httpMethod") == "GET":
        qs = event.get("queryStringParameters", {})
        url = qs.get("url")
        
    # Handle POST request (JSON Body)
    elif event.get("httpMethod") == "POST":
        try:
            body = json.loads(event.get("body", "{}"))
            url = body.get("url")
        except:
            return {
                "statusCode": 400,
                "headers": headers,
                "body": json.dumps({"success": False, "error": "Invalid JSON body"})
            }

    # Validation
    if not url:
        return {
            "statusCode": 400,
            "headers": headers,
            "body": json.dumps({"success": False, "error": "Missing url parameter"})
        }

    if not is_eporner_url(url):
        return {
            "statusCode": 400,
            "headers": headers,
            "body": json.dumps({"success": False, "error": "Only Eporner links allowed"})
        }

    # Processing
    try:
        session = get_session()
        data = extract_eporner(url, session)
        
        # Sort qualities dynamically as in original code
        sorted_qualities = []
        if data["qualities"]:
            sorted_items = sorted(
                data["qualities"].items(),
                key=lambda x: int(re.search(r'\d+', x[0]).group()) if re.search(r'\d+', x[0]) else 0,
                reverse=True
            )
            for q, link in sorted_items:
                sorted_qualities.append({"quality": q, "link": link})

        # Final successful response mimicking original data + sorted formats
        return {
            "statusCode": 200,
            "headers": headers,
            "body": json.dumps({
                "success": True,
                "data": {
                    "title": data["title"],
                    "thumbnail": data["thumbnail"] or "Not found",
                    "qualities": data["qualities"],
                    "sorted_links": sorted_qualities
                }
            })
        }

    except requests.exceptions.Timeout:
        return {
            "statusCode": 504,
            "headers": headers,
            "body": json.dumps({"success": False, "error": "Request to target site timed out"})
        }
    except Exception as e:
        return {
            "statusCode": 500,
            "headers": headers,
            "body": json.dumps({"success": False, "error": str(e)})
        }
