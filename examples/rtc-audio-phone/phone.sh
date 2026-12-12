#!/usr/bin/env bash
# 중계 서버(phone_server.py) + 바깥 nginx 주소 확인 + kat 번호 등록. 보통 rtc-audio-phone start 가 뒤에서 띄운다.
# 전화를 받을 수 있는 동안에만 phone.ready 파일이 있다. 먼저 rtc-audio-phone setup 을 해 둬야 한다.
#   --claude       rtc-audio 장치 대신 전화 전용 Claude(읽기·검색만)가 받는다 (RTC_AUDIO_PHONE_MODE=claude 와 같다)
#   --no-register  번호는 건드리지 않고 서버만 띄운다 (nginx 없이도 된다)
set -uo pipefail
cd "$(dirname "$0")"
die() { echo "✗ $*" >&2; exit 1; }
REGISTER=1; MODE=${RTC_AUDIO_PHONE_MODE:-bridge}
for a in "$@"; do case "$a" in --no-register) REGISTER=0 ;; --claude) MODE=claude ;; *) die "모르는 옵션: $a" ;; esac; done
case "$MODE" in
  claude) NEED=claude ;;
  bridge) NEED="pactl pacat parec" ;;
  *) die "RTC_AUDIO_PHONE_MODE 는 claude 또는 bridge 여야 해요" ;;
esac
PORT=${RTC_AUDIO_PHONE_PORT:-8792}; READY=$PWD/phone.ready; rm -f "$READY"
export RTC_AUDIO_PHONE_MODE=$MODE RTC_AUDIO_PHONE_PORT=$PORT
for c in uv $NEED ffmpeg python3 curl; do command -v $c >/dev/null || die "$c 가 없어요"; done
if [ "$MODE" = claude ]; then
  [ -n "${OPENAI_API_KEY:-}" ] || die "OPENAI_API_KEY 가 없어요 (받아쓰기에 씁니다)"
  [ -f ~/.claude/skills/pickle/SKILL.md ] || die "pickle 스킬이 없어요"
else
  SRC=${RTC_AUDIO_PHONE_BRIDGE_SOURCE:-rtc_speaker.monitor}; SNK=${RTC_AUDIO_PHONE_BRIDGE_SINK:-rtc_mic_sink}
  pactl list short sources | cut -f2 | grep -Fqx -- "$SRC" || die "$SRC 가 없어요. 먼저 rtc-audio start 를 실행하세요"
  pactl list short sinks | cut -f2 | grep -Fqx -- "$SNK" || die "$SNK 가 없어요. 먼저 rtc-audio start 를 실행하세요"
fi
(exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && die "$PORT 포트를 이미 쓰고 있어요"
if [ $REGISTER = 1 ]; then python3 auth.py ready || die "설정이 덜 됐어요. 먼저 rtc-audio-phone setup 을 실행하세요"; P=$(python3 auth.py check-kat) || die "$P"; else python3 auth.py setup || exit 1; fi
URL=$(python3 auth.py show-url)

PIDS=()
cleanup() { trap - EXIT; rm -f "$READY"; kill "${PIDS[@]}" 2>/dev/null; wait 2>/dev/null; echo "껐어요. 지금 걸려 오는 전화는 받지 않아요."; }
trap cleanup EXIT; trap 'exit 130' INT TERM

uv run -q --script phone_server.py & PIDS+=($!)
for _ in $(seq 60); do (exec 3<>/dev/tcp/127.0.0.1/$PORT) 2>/dev/null && break; kill -0 ${PIDS[0]} 2>/dev/null || die "서버가 안 떴어요"; sleep 0.5; done

# 바깥 주소(nginx)로 토큰 없이 열어 401 이 와야 우리 서버까지 닿은 것이다
if [ -n "$URL" ]; then
  CODE=
  for _ in $(seq 10); do
    CODE=$(curl -s -m 5 -o /dev/null -w '%{http_code}' --http1.1 -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' "https://${URL#wss://}")
    [ "$CODE" = 401 ] && break; sleep 2; done
  [ "$CODE" = 401 ] || die "$URL 로 이 서버에 닿지 않아요 (HTTP $CODE, 401 이어야 함). 502·000: nginx 가 이 컴퓨터에 못 닿음. 404: proxy_pass 주소 끝에 / 나 경로를 붙이지 않았는지 확인하세요"
fi
if [ $REGISTER = 1 ]; then python3 register.py "$URL" || exit 1; fi
echo $$ > "$READY"; echo "✓ 전화 받을 준비가 됐어요"
wait -n "${PIDS[@]}"; echo "서버가 멈췄어요. rtc-audio-phone start 를 다시 실행하세요." >&2; exit 1
