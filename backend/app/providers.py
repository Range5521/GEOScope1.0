import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
import tldextract

extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True)
CATALOG = {
    "deepseek": ("DeepSeek", "global", {"deepseek-flash": "DeepSeek Flash", "deepseek-v4-pro": "DeepSeek V4 Pro"}),
    "openai": ("ChatGPT", "global", {"gpt-5-mini": "GPT-5 mini", "gpt-5": "GPT-5"}),
    "qwen": ("千问", "cn", {"qwen-plus": "Qwen Plus", "qwen-max": "Qwen Max"}),
}


def hostname(value):
    try:
        url = urlsplit(value if "://" in value else "https://" + value)
        if url.scheme not in ("http", "https") or url.username is not None or not url.hostname:
            return ""
        host = url.hostname.rstrip(".").encode("idna").decode().lower()
        if not re.fullmatch(r"[a-z0-9.-]+", host) or not extract(host).top_domain_under_public_suffix:
            return ""
        return host
    except (ValueError, UnicodeError):
        return ""


def normalize(provider, data):
    sources = {}
    text = ""
    searched = False
    truncated = False
    unresolved = False

    def record(item, cited, **location):
        nonlocal unresolved
        url = item.get("url", "")
        if not url.startswith(("https://", "http://")) or not hostname(url):
            unresolved |= cited
            return
        entry = sources.setdefault(url, dict(id=f"s{len(sources)+1}", url=url,
                                            title=item.get("title") or hostname(url), cited=False))
        if cited:
            entry.update(cited=True, **location)

    if provider == "deepseek":
        truncated = data.get("stop_reason") != "end_turn"
        for block in data["content"]:
            if block["type"] == "web_search_tool_result" and isinstance(block["content"], list):
                searched = True
                for item in block["content"]:
                    record(item, False)
            if block["type"] == "text":
                start = len(text)
                text += block["text"]
                for item in block.get("citations") or []:
                    record(item, True, start=start, end=len(text))
    elif provider == "openai":
        truncated = data["status"] != "completed"
        for block in data["output"]:
            if block["type"] == "web_search_call" and block["status"] == "completed":
                searched |= block.get("action", {}).get("type") == "search"
                for item in block.get("action", {}).get("sources", []):
                    record(item, False)
            if block["type"] == "message":
                for part in block["content"]:
                    for item in part.get("annotations", []):
                        if item["type"] == "url_citation":
                            record(item, True, start=len(text)+item["start_index"], end=len(text)+item["end_index"])
                    text += part.get("text", "")
    else:
        output = data["output"]
        choice = output["choices"][0]
        text = choice["message"]["content"]
        truncated = choice["finish_reason"] != "stop"
        results = output.get("search_info", {}).get("search_results", [])
        searched = bool(results)
        markers = set(re.findall(r"\[ref_(\d+)\]", text))
        for item in results:
            index = str(item["index"])
            record(item, index in markers, marker=f"[ref_{index}]")
        unresolved |= bool(markers - {str(i["index"]) for i in results})
    if not text.strip():
        raise ValueError("empty")
    return dict(text=text, sources=list(sources.values()), created_at=datetime.now(timezone.utc).isoformat(),
                search_status="executed" if searched else "unknown",
                finish="truncated" if truncated else "complete",
                source_status="unresolved" if unresolved else "available" if sources else "absent")


async def sample(provider, model, question, key):
    messages = [{"role":"user", "content":question}]
    headers = {"Authorization":"Bearer " + key}
    if provider == "deepseek":
        url = "https://api.deepseek.com/anthropic/v1/messages"
        headers = {"x-api-key":key, "anthropic-version":"2023-06-01"}
        body = dict(messages=messages, thinking={"type":"disabled"}, max_tokens=4096,
                    tools=[dict(type="deepseek_web_search", name="deepseek_web_search")])
    elif provider == "openai":
        url = "https://api.openai.com/v1/responses"
        body = dict(input=question, tools=[{"type":"web_search"}], tool_choice="required",
                    include=["web_search_call.action.sources"], store=False)
    else:
        url = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text-generation/generation"
        body = dict(input=dict(messages=messages), parameters=dict(result_format="message", enable_search=True,
                    search_options=dict(forced_search=True, enable_source=True, enable_citation=True,
                                        citation_format="[ref_<number>]")))
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(url, headers=headers, json=dict(model=model, **body))
        response.raise_for_status()
        data = response.json()
        return dict(model_id=data.get("model") or model, **normalize(provider, data))

