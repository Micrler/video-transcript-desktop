import json
import os
import re
from pathlib import Path
from typing import Iterator

try:
    import requests
except ImportError:
    requests = None


DEFAULT_CONFIG = {
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-flash",
    "api_key": "",
    "temperature": 0.3,
    "max_context_chars": 50000,
}

PROVIDERS = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "key_env": "DEEPSEEK_API_KEY",
    }
}

_KNOWN_KEYS = tuple(DEFAULT_CONFIG)


def config_path(data_dir) -> Path:
    return Path(data_dir) / "ai_config.json"


def load_config(path) -> dict:
    try:
        with Path(path).open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return DEFAULT_CONFIG.copy()
    except (OSError, ValueError, TypeError):
        return DEFAULT_CONFIG.copy()

    config = DEFAULT_CONFIG.copy()
    config.update({key: data[key] for key in _KNOWN_KEYS if key in data})
    return config


def save_config(path, config) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {key: config[key] for key in _KNOWN_KEYS if key in config}
    temporary_path = path.with_name(path.name + ".tmp")
    with temporary_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temporary_path, path)


def masked_key(key: str) -> str:
    if not key:
        return ""
    if len(key) >= 10:
        return key[:4] + "…" + key[-4:]
    return "…" * len(key)


def resolve_key(config, env=None) -> str:
    key = config.get("api_key", "")
    if key:
        return key
    environment = os.environ if env is None else env
    provider = PROVIDERS.get(config.get("provider", ""), {})
    return environment.get(provider.get("key_env", ""), "")


class ChatError(RuntimeError):
    def __init__(self, message, status=None, hint=""):
        super().__init__(message)
        self.status = status
        self.hint = hint


def map_http_error(status: int, body: str) -> ChatError:
    safe_body = re.sub(r"sk-[A-Za-z0-9_\-]+", "sk-***", str(body))[:300]
    explanations = {
        401: ("API Key 无效", "请到「AI 设置」检查并更新 API Key。"),
        402: ("账户余额不足", "请检查账户余额后再重试。"),
        403: ("当前 API Key 没有访问权限", "请到「AI 设置」检查模型和账户权限。"),
        429: ("请求过于频繁，已触发限流", "请稍后重试。"),
        400: ("请求参数错误或上下文过长", "请缩短输入内容或调整上下文长度后重试。"),
    }
    if status in explanations:
        title, hint = explanations[status]
    elif 500 <= status <= 599:
        title, hint = "AI 服务端暂时异常", "请稍后重试。"
    else:
        title, hint = "AI 请求失败", "请检查「AI 设置」后稍后重试。"
    details = f"：{safe_body}" if safe_body else ""
    return ChatError(f"{title}（HTTP {status}）{details}", status=status, hint=hint)


def parse_stream(lines) -> Iterator[dict]:
    """Parse content and usage events from an OpenAI-compatible SSE stream."""
    usage = {}
    saw_done = False
    for line in lines:
        if isinstance(line, bytes):
            line = line.decode("utf-8", errors="replace")
        line = line.strip()
        if not line or line.startswith(":") or not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            if not saw_done:
                yield {"type": "done", "usage": usage}
                saw_done = True
            return
        try:
            chunk = json.loads(payload)
        except (TypeError, ValueError):
            continue
        if not isinstance(chunk, dict):
            continue
        if isinstance(chunk.get("usage"), dict):
            usage.update(chunk["usage"])
        choices = chunk.get("choices")
        if not isinstance(choices, list):
            continue
        if choices:
            choice = choices[0]
            delta = choice.get("delta", {}) if isinstance(choice, dict) else {}
            content = delta.get("content") if isinstance(delta, dict) else None
            if isinstance(content, str) and content:
                yield {"type": "delta", "text": content}
    if not saw_done:
        yield {"type": "incomplete", "usage": usage}


class ChatClient:
    def __init__(self, config: dict, session=None, timeout=(10, 5)):
        self.config = config
        self.session = session
        # Continuous SSE traffic resets the read timer; 5s bounds stalled reads.
        self.timeout = timeout

    def stream(self, messages, on_delta=None, cancel=None) -> dict:
        if cancel is not None and cancel.is_set():
            return {"text": "", "usage": {}, "stopped": True}
        if requests is None:
            raise ChatError(
                "当前 Python 环境缺少 requests 组件",
                hint="请在程序使用的 Python 环境里安装 requests，或换用自带 requests 的环境。",
            )
        key = resolve_key(self.config)
        if not key:
            raise ChatError("未配置 API Key", hint="打开 AI 设置填写 Key 后再试")

        url = self.config["base_url"].rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {key}"}
        payload = {
            "model": self.config["model"],
            "messages": messages,
            "temperature": self.config["temperature"],
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        post = self.session.post if self.session is not None else requests.post
        try:
            response = post(url, headers=headers, json=payload, stream=True, timeout=self.timeout)
        except requests.RequestException as exc:
            raise ChatError(f"连接大模型失败：{exc}", hint="检查网络或代理，稍后重试") from exc

        text = []
        usage = {}
        stopped = False
        try:
            if response.status_code != 200:
                raise map_http_error(response.status_code, response.text)
            def lines():
                nonlocal stopped
                iterator = iter(response.iter_lines(decode_unicode=True, chunk_size=1))
                while True:
                    if cancel is not None and cancel.is_set():
                        stopped = True
                        response.close()
                        return
                    try:
                        line = next(iterator)
                    except StopIteration:
                        return
                    if cancel is not None and cancel.is_set():
                        stopped = True
                        response.close()
                        return
                    yield line
            for event in parse_stream(lines()):
                if event["type"] == "delta":
                    if cancel is not None and cancel.is_set():
                        stopped = True
                        break
                    delta = event["text"]
                    text.append(delta)
                    if on_delta is not None:
                        on_delta(delta)
                elif event["type"] == "done":
                    usage = event.get("usage", {})
                elif event["type"] == "incomplete" and not stopped:
                    raise ChatError("回答连接提前结束，请重试。")
            if not text and not stopped:
                raise ChatError("AI 未返回回答，请稍后重试。")
        except requests.RequestException as exc:
            if cancel is not None and cancel.is_set():
                stopped = True
            else:
                raise ChatError(f"连接大模型失败：{exc}", hint="检查网络或代理，稍后重试") from exc
        finally:
            response.close()
        return {"text": "".join(text), "usage": usage, "stopped": stopped}
