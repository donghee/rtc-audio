# parallel-assistant

An experiment: hand over **several lookups at once**. Each one gets its own new Claude Code (Haiku or Opus) as a Claude Code background session, up to five at a
time, and the answers come back as one report. [`rtc-audio-live`](../rtc-audio-live) uses the same code for `ask_quick`, so light questions on a call
don't wait for a long job.

```bash
./parallel-assistant "파이썬 최신 버전을 찾아 줘" "TCP 와 UDP 의 차이를 설명해 줘"
./parallel-assistant --dir ~/src/myproject "이 프로젝트가 무엇인지 설명해 줘" "설정 파일이 어디 있는지 찾아 줘"
```

In tmux each one opens in a floating pane that closes by itself when it is done (needs the agent-mode skill; `PARALLEL_SHOW=team` puts them side by side, `background` opens none).
Or watch them in `claude agents` (Space: peek, Enter: open); they are named after the task, and the last ten finished ones of a run stay there (`claude rm <id>` removes one). The report goes to `~/.local/share/parallel-assistant/` (`PARALLEL_DIR`), readable
only by you. It exits 1 if any task was not done.

Haiku sees every task first. Searches, facts, summaries and short explanations it answers itself; design, root causes and judgment across many sources it
passes on to Opus in a new session, which costs about 5 s extra. Change the models with `PARALLEL_MODEL` (`haiku`) and `PARALLEL_COMPLEX_MODEL` (`opus`).

- What a model wrote is read by code (`parse`): a missing or decorated marker doesn't lose the answer, the spoken version is stripped of addresses and lists and cut to
  three sentences, and a task without an answer is tried once more with the bigger model. `python3 test_parallel.py` checks this without a model.
- They can only read the folder given with `--dir` (nothing without it) and search the web: no commands, no edits, no MCP servers, not `.env` files.
  So they can't get in each other's way. Work that needs more is reported as not done; give it to your main Claude.
- They don't know your conversation. Write each task so that it can be understood alone.
- A plain answer took 5 to 6 s, a web search about 12 s; starting a background session is 2 to 3 s of that.
- Run it in (or give `--dir`) a folder that you have trusted in Claude Code; otherwise the session does not start.
- The answer is read from Claude Code's session files in `~/.claude`, which are not a documented interface: no command prints just the final answer.
- It uses your Claude subscription, not `ANTHROPIC_API_KEY`.
