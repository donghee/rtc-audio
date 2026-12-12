#!/bin/bash
# Claude Code Stop hook (simple): say Claude's last answer as 2-3 short spoken sentences,
# then start voice recording again in the same tmux pane (voice tap mode), so you can just keep talking.
#   off: touch ~/.claude/tts-off   ·   speak but don't restart recording: touch ~/.claude/tts-no-autotap
#   voice: EDGE_VOICE (edge-tts voice name)   ·   log: ~/.cache/claude-tts-simple.log
[ -n "$CLAUDE_TTS_CHILD" ] && exit 0                  # the summary's own claude -p must not run this again
[ -f ~/.claude/tts-off ] && exit 0
DIR=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
LAST=$(jq -r '.last_assistant_message // empty')
[ -z "$LAST" ] && exit 0
umask 077; mkdir -p ~/.cache   # the log holds answer text: keep it private, not in /tmp
LOG=~/.cache/claude-tts-simple.log; CUR=~/.cache/claude-tts-simple.pid

(
  SPEECH=$(CLAUDE_TTS_CHILD=1 timeout 60 claude -p --model haiku --setting-sources "" --strict-mcp-config \
    --mcp-config '{"mcpServers":{}}' --disable-slash-commands --tools "" --no-session-persistence \
    "Rewrite the answer below as 2-3 short sentences to be spoken aloud, in the language it is written in.
Conclusion first. Don't read code, paths, URLs, tables or symbols. If it ends with a question for the user, end with that question.
Output only the sentences.

$LAST" 2>>"$LOG")
  [ -z "$SPEECH" ] && { echo "$(date) empty summary" >> "$LOG"; exit 0; }
  echo "$(date) $SPEECH" >> "$LOG"
  # a newer answer replaces the one being read
  [ -f "$CUR" ] && kill -- "-$(cat "$CUR")" 2>/dev/null
  setsid bash -c 'uv run -q --script "$1" "$2" | mpv --no-video --really-quiet --cache=no -' _ "$DIR/edge_speak.py" "$SPEECH" &
  echo $! > "$CUR"; wait $!
  [ "$(cat "$CUR" 2>/dev/null)" = "$!" ] || exit 0  # cut off by a newer answer: don't start recording
  rm -f "$CUR"
  [ -f ~/.claude/tts-no-autotap ] && exit 0
  [ -n "$TMUX_PANE" ] || exit 0
  jq -e '.voice.enabled == true and .voice.mode == "tap"' ~/.claude/settings.json >/dev/null 2>&1 || exit 0
  "$DIR/claude-voice-tap" on "$TMUX_PANE" >>"$LOG" 2>&1
) </dev/null >/dev/null 2>&1 &
disown
exit 0
