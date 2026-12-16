"""Optional Phi chat on this machine. The endpoint cannot be a public host."""
import json
from app.chrome_policy import instruction, preference, chrome_request
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request
from app.offline import local_opener, require_local_url

SETUP = """로컬 Phi-4-mini가 연결되어 있지 않습니다. 질문과 코드는 외부로 보내지 않았고, 인터넷 모델로 다시 시도하지 않습니다.
모델 파일은 처음 한 번만 받은 뒤 외부 통신을 끊고 사용하세요.

Ollama, 이 컴퓨터에서만 수신:
OLLAMA_HOST=127.0.0.1:11434 ollama serve
PYNOTE_LOCAL_URL=http://127.0.0.1:11434/api/chat PYNOTE_LOCAL_MODEL=phi4-mini python script/server.py

llama.cpp, 이미 받은 GGUF 파일:
llama-server -m microsoft_Phi-4-mini-instruct-Q4_K_M.gguf --host 127.0.0.1 --port 8088 --jinja -c 8192
PYNOTE_LOCAL_URL=http://127.0.0.1:8088/v1/chat/completions PYNOTE_LOCAL_MODEL=phi4-mini python script/server.py

대화창의 로컬 Phi-4-mini를 켠 질문만 127.0.0.1로 전달됩니다. 모델이 만든 코드는 검토용이며 자동 실행하지 않습니다."""

SYSTEM = ("너는 이 컴퓨터 안에서만 동작하는 코드 도우미다. 한국어로 답한다. "
          "없는 파일이나 실행 결과를 단정하지 않는다. 코드는 검토용 초안으로만 제시한다.")


class LocalModel:
    def __init__(self, url="", model="phi4-mini", timeout=120):
        self.model = str(model or "")
        self.timeout = timeout
        self.url = ""
        if not url:
            return
        if not self.model or len(self.model) > 80 or any(c in self.model for c in " /\\\n"):
            raise ValueError("로컬 모델 이름을 확인하세요.")
        parts = urlsplit(url)
        host = parts.hostname
        if (parts.scheme != "http" or host not in {"127.0.0.1", "::1"} or parts.username
                or parts.password or parts.query or parts.fragment or not parts.port):
            raise ValueError("로컬 모델은 인증정보 없는 http://127.0.0.1 또는 http://[::1]만 사용할 수 있습니다.")
        self.url = parts.geturl()
        self.opener = local_opener()

    def answer(self, question):
        if not self.url:
            return {"text": SETUP, "focus": None, "local": False}
        from engine.long_input import NOTE_SYSTEM,cost,summarize
        original=question
        if cost(question)>2048:
            def invoke(mode,data):
                reply=self._request(NOTE_SYSTEM,json.dumps({"mode":mode,**data},ensure_ascii=False))
                if not reply.get("local"):raise ValueError("로컬 모델 연결 실패로 취합을 중단했습니다.")
                return reply["text"]
            question,_=summarize(question,"질문",4096,invoke)
        response=self._request(SYSTEM+instruction(original),question)
        if not response.get("local"):return response
        return self.review(original,response["text"])

    def _request(self,system,question):
        payload = {"model": self.model, "messages": [
            {"role": "system", "content": system}, {"role": "user", "content": question}]}
        if self.url.endswith("/api/chat"):
            payload["stream"] = False
            payload["options"] = {"num_predict": 800}
        else:
            payload["max_tokens"] = 800
        request = Request(require_local_url(self.url), json.dumps(payload).encode(), {"Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(200_001)
        except (TimeoutError, URLError, OSError):
            return {"text": "로컬 모델에 연결하지 못했습니다. 외부 모델로는 다시 시도하지 않습니다.",
                    "focus": None, "local": False}
        if len(raw) > 200_000:
            raise ValueError("로컬 모델 응답이 너무 큽니다.")
        try:
            body = json.loads(raw)
            text = body["message"]["content"] if self.url.endswith("/api/chat") else body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("로컬 모델 응답을 해석할 수 없습니다.") from exc
        if body.get("done_reason")=="length" or (body.get("choices") and body["choices"][0].get("finish_reason")=="length"):
            raise ValueError("로컬 모델의 응답이 잘려 표시하지 않았습니다.")
        return {"text":text,"local":True}

    @staticmethod
    def review(question,text):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("로컬 모델이 빈 응답을 반환했습니다.")
        if chrome_request(question) and ("webdriver.Chrome(" in text or "from selenium" in text or "das_common" in text):
            common = preference(question)
            if (common and ("webdriver.Chrome(" in text or "das_common" not in text)) or (not common and "das_common" in text):
                return {"text":"요청한 공통 모듈 사용 방식과 달라 모델 초안을 보류했습니다." + instruction(question),
                        "focus":None, "local":True}
        return {"text": "로컬 Phi · 이 컴퓨터 안에서 생성 · 자동 실행하지 않음\n" + text.strip(),
                "focus": None, "local": True}
