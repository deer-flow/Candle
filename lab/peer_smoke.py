import json
import subprocess
import sys

code = """
from candle.chp.peer import *; from candle.chp.schema import *
class H(Host):
    def hello(self): print("noise"); return Manifest(protocol="chp/1",host="x",version="1",build={},taps=(),changes=(),roots={"inputs":"i","work":"w","deliver":"d"},dialects=("openai.chat",),assembly="launch")
    def put(self,turn,names): raise Refused("upload","no")
serve(H)
"""
p = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
for i, (c, a) in enumerate((("hello", {}), ("put", {"turn": 1, "names": []}), ("nope", {}), ("cancel", {})), 1):
    p.stdin.write(json.dumps({"q": i, "call": c, "ms": 1, "args": a}).encode() + b"\n")
p.stdin.close()
print(p.stdout.read().decode())
print("stderr:", p.stderr.read().decode()[:200], "exit", p.wait(5))
