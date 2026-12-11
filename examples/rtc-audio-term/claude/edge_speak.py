# /// script
# dependencies = ["edge-tts"]
# ///
# Stream speech for the text in argv[1] as mp3 to stdout (edge-tts). Voice: EDGE_VOICE (default ko-KR-SunHiNeural).
import asyncio, os, sys, edge_tts
async def main(text):
    out = sys.stdout.buffer
    async for c in edge_tts.Communicate(text, os.environ.get("EDGE_VOICE", "ko-KR-SunHiNeural")).stream():
        if c["type"] == "audio":
            out.write(c["data"]); out.flush()
asyncio.run(main(sys.argv[1]))
