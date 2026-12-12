"""모델 없이 하는 시험: 답을 해석하는 것과, 넘기고 다시 하는 순서.  python3 test_parallel.py"""
import asyncio, parallel as P
from parallel import Answer, parse, speakable
ok = lambda name, x: (print("✓" if x else "✗", name), bad.append(name) if not x else None)
bad = []
ok("약속한 모양", parse("ANSWER\n짧은 답이다.\n---\n1. 자세한 글") == Answer("ANSWER", "짧은 답이다.", "1. 자세한 글"))
ok("강조한 표시도 안다", parse("**COMPLEX**").kind == "COMPLEX" and parse("NEEDS_MAIN.").kind == "NEEDS_MAIN" and parse("NEEDS_MAIN\n이유").kind == "NEEDS_MAIN")
ok("표시가 없어도 답을 잃지 않는다", parse("한라산이에요.") == Answer("ANSWER", "한라산이에요.", "한라산이에요."))
ok("한 줄에 붙여 써도 된다", parse("ANSWER: 한라산이에요.").detail == "한라산이에요.")
ok("본문에 나온 말에 속지 않는다", parse("ANSWER\nNEEDS_MAIN 은 표시의 이름이고 COMPLEX 도 그렇다.").kind == "ANSWER")
ok("빈 답은 실패다", parse("").kind == parse("ANSWER\n").kind == parse(None).kind == "FAILED")
ok("말할 글에 주소와 기호가 없다", speakable("## 제목\n- **하나** [링크](https://a.b/c) https://x.y\n| 표 |\n") == "제목 하나 링크")
ok("말할 글은 세 문장까지", speakable("하나다. 둘이다. 셋이다. 넷이다.") == "하나다. 둘이다. 셋이다.")
def run(*kinds):
    async def one(task, model, rules, effort): used.append(model); return Answer(left.pop(0), "말", "글")
    used, left, t = [], list(kinds), P.Parallel(); t.one = one
    return asyncio.run(t.ask("일")).kind, used
ok("가벼운 일은 한 번에", run("ANSWER") == ("ANSWER", [P.MODEL]))
ok("어려운 일은 큰 모델로", run("COMPLEX", "ANSWER") == ("ANSWER", [P.MODEL, P.COMPLEX_MODEL]))
ok("실패하면 한 번만 더", run("FAILED", "FAILED") == ("FAILED", [P.MODEL, P.COMPLEX_MODEL]))
ok("못 하는 일은 바로 돌려준다", run("NEEDS_MAIN") == ("NEEDS_MAIN", [P.MODEL]))
raise SystemExit(bool(bad))
