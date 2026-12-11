#!/bin/bash
# Claude Code status line (simple): the auto-send countdown of claude-voice-tap, then the model name.
# While recording in this pane, a circle fills as the dictated text stays unchanged; full = sent.
# The circles are Nerd Font icons (the rtc-audio-term page embeds them, so they show on any device).
IN=$(cat)
MODEL=$(jq -r '.model.display_name // "Claude"' <<<"$IN")
REC=""
S=~/.cache/claude-voice-autosend
if [ -n "$TMUX_PANE" ] && [ -f "$S" ] && [ -n "$(find "$S" -newermt '-3 seconds' 2>/dev/null)" ]; then
  read -r pane changed ms len < "$S"
  if [ "$pane" = "$TMUX_PANE" ]; then
    G=(󰝦 󰪞 󰪟 󰪠 󰪡 󰪢 󰪣 󰪤 󰪥)   # empty circle, then 1/8 ... 8/8
    step=0
    if [ "${len:-0}" -gt 0 ]; then
      step=$(( ($(date +%s%3N) - changed) * 8 / ms )); (( step > 8 )) && step=8; (( step < 0 )) && step=0
    fi
    REC=$(printf '\033[1;31m%s\033[0m ' "${G[step]}")
  fi
fi
printf '%s%s\n' "$REC" "$MODEL"
