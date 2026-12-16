"""Chat shapes for the local models. Tokens follow each vendor template, not one shared prompt."""
import os

PROFILES = {
    "phi4-mini": {"name": "Microsoft Phi-4-mini 3.8B", "family":"phi", "architectures":["phi3"],
                  "thinking":False, "thinking_default":False,"context":4096,"min_build":"Phi-4-mini 지원 llama.cpp"},
    "gemma3-1b": {"name":"Google Gemma 3 1B","family":"gemma3","architectures":["gemma3"],
                  "thinking":False,"thinking_default":False,"context":2048,"min_build":"Gemma 3 지원 llama.cpp"},
    "gemma3-4b": {"name":"Google Gemma 3 4B","family":"gemma3","architectures":["gemma3"],
                  "thinking":False,"thinking_default":False,"context":2048,"min_build":"Gemma 3 지원 llama.cpp"},
    "granite-4.2-3b": {"name": "IBM Granite 4.2 3B", "family": "granite", "architectures": ["granite"],
                       "thinking": True, "thinking_default": True, "context": 2048, "min_build": "Granite 4.2를 읽는 llama.cpp b10603 이상"},
    "lfm3-1.7b": {"name": "LiquidAI LFM3 1.7B", "family": "lfm3", "architectures": ["lfm3"],
                  "thinking": True, "thinking_default": True, "context": 2048, "min_build": "llama.cpp b11960(v0.8.0) 이상"},
    "gemma4-12b": {"name": "Google Gemma 4 12B", "family": "gemma4", "architectures": ["gemma4"],
                   "thinking": True, "thinking_default": False, "context": 2048, "min_build": "Gemma 4 12B 지원 llama.cpp"},
    "gemma4-e4b": {"name": "Google Gemma 4 E4B", "family": "gemma4", "architectures": ["gemma4"],
                   "thinking": True, "thinking_default": False, "context": 2048, "min_build": "Gemma 4 지원 llama.cpp"},
    "gemma4-e2b": {"name": "Google Gemma 4 E2B", "family": "gemma4", "architectures": ["gemma4"],
                   "thinking": True, "thinking_default": False, "context": 2048, "min_build": "Gemma 4를 읽는 llama.cpp b12531 이상"},
}


def default_threads():
    count = os.cpu_count() or 1
    return max(1, min(6, count // 2))


def profile(profile_id):
    if profile_id not in PROFILES:
        raise KeyError("지원 목록에 없는 모델입니다.")
    return PROFILES[profile_id]


def render_chat(profile_id, messages, thinking=None):
    item = profile(profile_id)
    if thinking is None:
        thinking = item["thinking_default"]
    if thinking and not item["thinking"]:
        raise ValueError("이 모델은 thinking 전환을 지원하지 않습니다.")
    if item["family"]=="phi":
        return "".join(f"<|{m['role']}|>{m['content']}<|end|>" for m in messages)+"<|assistant|>"
    if item["family"]=="gemma3":
        return "<bos>"+"".join("<start_of_turn>"+("model" if m["role"]=="assistant" else "user")+"\n"+m["content"]+"<end_of_turn>\n" for m in messages)+"<start_of_turn>model\n"
    if item["family"] == "gemma4":
        return _gemma(messages, thinking)
    if item["family"] == "lfm3":
        return _lfm(messages, thinking)
    return _chatml(messages, thinking, item["family"] == "granite")


def _chatml(messages, thinking, granite):
    parts = []
    for message in messages:
        parts.append(f"<|im_start|>{message['role']}\n{message['content']}<|im_end|>\n")
    parts.append("<|im_start|>assistant\n")
    if granite and thinking:
        parts.append("<think>\n")
    elif not thinking:
        parts.append("")
    return "".join(parts)


def _lfm(messages, thinking):
    system = next((message["content"] for message in messages if message["role"] == "system"), "You are a helpful assistant trained by Liquid AI.")
    user = next(message["content"] for message in reversed(messages) if message["role"] == "user")
    prompt = f"<|startoftext|><|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n<|im_start|>assistant\n"
    if thinking:
        prompt += "<think>\n"
    return prompt


def _gemma(messages, thinking):
    user = next(message["content"] for message in reversed(messages) if message["role"] == "user")
    if thinking:
        return f"<bos><|turn>system\n<|think|>\n<turn|>\n<|turn>user\n{user}<turn|>\n<|turn>model\n"
    return f"<bos><|turn>user\n{user}<turn|>\n<|turn>model\n"
