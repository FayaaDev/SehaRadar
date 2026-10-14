"""Arabic synthetic model output, retaining the ingestion smoke assertions."""

import json
from http.server import ThreadingHTTPServer
import time

from fixture import Handler


class ArabicHandler(Handler):
    model_requests = 0
    assessment_requests = 0
    embedding_requests = 0
    assessment_mode = "fail"
    assessment_delay = 0

    def do_POST(self):
        if self.path == "/v1/classify":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            assert data["share_data"] is False
            return self.reply(200, {"results": [{"label": "public health, medicine or health care", "confidence": 0.95}]})
        if self.path == "/assessment/control":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            ArabicHandler.assessment_mode = data["mode"]
            ArabicHandler.assessment_delay = data.get("delay", 0)
            return self.reply(200, {"status": "ok"})
        if self.path == "/assessment":
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            ArabicHandler.assessment_requests += 1
            mode = ArabicHandler.assessment_mode
            time.sleep(ArabicHandler.assessment_delay)
            return self.reply(200, {"mode": mode})
        if self.path.endswith("/embeddings"):
            ArabicHandler.embedding_requests += 1
            return self.reply(500, {"error": "Unexpected embedding request"})
        super().do_POST()

    def reply(self, status, value, content_type="application/json"):
        if self.path == "/v1/chat/completions":
            ArabicHandler.model_requests += 1
        if self.path == "/health":
            value["model_requests"] = ArabicHandler.model_requests
            value["assessment_requests"] = ArabicHandler.assessment_requests
            value["embedding_requests"] = ArabicHandler.embedding_requests
        if self.path == "/v1/chat/completions" and status == 200:
            message = value["choices"][0]["message"]
            story = json.loads(message["content"])
            story["headline"] += " — خبر تجريبي للتحقق من النشر"
            story["body"] = "هذا محتوى عربي اصطناعي للاختبار، وليس خبراً حقيقياً.\n" + story["body"]
            message["content"] = json.dumps(story)
        super().reply(status, value, content_type)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8090), ArabicHandler).serve_forever()
