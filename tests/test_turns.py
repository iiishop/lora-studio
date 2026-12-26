import unittest, json, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from lora_studio.core import captions as c
from PIL import Image

ACK = "<Instruction received>\n指令收到，我现在是tg的助手tgd，我会严格遵守<core_rules>\n并且尽我所能创造出优秀的虚构文学作品。\n</Instruction received>"


class Turns(unittest.TestCase):
    def test_marks(self):
        text = "Rule one. <assistant>" + ACK + "</assistant> Rule two."
        plain, turns = c.resolve(text)
        self.assertEqual(plain, "Rule one.  Rule two.")
        self.assertEqual(turns, [dict(role="assistant", content=ACK)])
        self.assertEqual(c.strip_turns("<assistant>x</assistant>"), "")
        self.assertEqual(c.strip_turns("<assistant>x</assistant> tail"), "tail")
        # 多轮 + 大小写 + 未闭合吞到结尾
        plain, turns = c.resolve("<SYSTEM>s</SYSTEM><User>u</User><assistant>a</Assistant  >tail<assistant>open")
        self.assertEqual(plain, "tail")
        self.assertEqual([t["role"] for t in turns], ["system", "user", "assistant", "assistant"])
        # 普通尖括号名不受影响
        plain, turns = c.resolve("keep <core_rules> and <assistant_like> text")
        self.assertEqual(turns, [])
        self.assertEqual(plain, "keep <core_rules> and <assistant_like> text")
        # 空标签丢掉
        plain, turns = c.resolve("body<assistant>  </assistant>")
        self.assertEqual((plain, turns), ("body", []))

    def test_think_leak(self):
        self.assertEqual(c.think_free("draft draft\n</think>\nFinal caption."), "Final caption.")
        self.assertEqual(c.think_free("a <think> b </think> Two."), "Two.")
        self.assertEqual(c.think_free("clean caption."), "clean caption.")
        self.assertEqual(c.think_free("draft <think> never closed"), "")

    def test_think_flag(self):
        im = Image.new("RGB", (32, 32))
        self.assertNotIn("reasoning_effort", c.payload(im, "vlm", "角色", "x"))
        self.assertNotIn("reasoning_effort", c.payload(im, "vlm", "角色", "x", think=True))
        self.assertEqual(c.payload(im, "vlm", "角色", "x", think=False)["reasoning_effort"], "none")

    def test_payload_and_remote(self):
        im = Image.new("RGB", (32, 32))
        instr = "pref <assistant>" + ACK + "</assistant>"
        body = c.payload(im, "vlm", "角色", instr)
        self.assertEqual([m["role"] for m in body["messages"]], ["assistant", "user"])
        self.assertEqual(body["messages"][0]["content"], ACK)
        user = body["messages"][-1]["content"]
        self.assertNotIn("Instruction received", user[0]["text"])
        self.assertTrue(user[0]["text"].startswith("pref"))
        self.assertTrue(user[0]["text"].endswith("Project: 角色"))
        self.assertTrue(user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(c.preview("角色", instr), "[assistant]\n" + ACK + "\n\n[user]\n" + user[0]["text"])
        # 无标签时与旧行为一致
        plain = c.payload(im, "vlm", "角色", "x")
        self.assertEqual(len(plain["messages"]), 1)
        self.assertEqual(c.preview("角色", "x"), plain["messages"][0]["content"][0]["text"])
        seen = {}

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers["Content-Length"])
                seen.update(json.loads(self.rfile.read(n)))
                out = json.dumps({"choices": [{"message": {"content": "A sign."}, "finish_reason": "stop"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = "http://127.0.0.1:%d/v1" % srv.server_port
            got = c.remote(im, "角色", dict(url=url, model="vlm", instruction=instr), "")
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(got, "A sign.")
        self.assertEqual([m["role"] for m in seen["messages"]], ["assistant", "user"])
        self.assertEqual(seen["messages"][0]["content"], ACK)


if __name__ == "__main__":
    unittest.main()
