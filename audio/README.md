# Local speech evaluation

Use a local English voice and Whisper to measure how much a spoken question changes
before retrieval. The adapter runs on the host so that the OS voice and model can stay
offline. It never opens the microphone. Its default loopback port is 18765.

## Start from the repository root

The macOS path requires the Samantha voice, FFmpeg and OpenAI Whisper. Homebrew users
can install the two tools with `brew install ffmpeg openai-whisper`. On Linux, install
FFmpeg, eSpeak NG and the Python package `openai-whisper` in a dedicated environment.
The Linux path uses eSpeak NG's US English voice. For either OS, install a trusted
`base.en.pt` checkpoint at `~/.cache/whisper/base.en.pt`, or pass its path to
`--model`. The service fails closed if the file is absent. It never requests a
named model online. Keep model weights outside the checkout.

```sh
python3 -m unittest discover -s audio -v
./audio/run.sh
# Alternatively, set WHISPER_PYTHON to the interpreter in your Whisper environment.
```

The process loads the model once on CPU with two threads. Stop it with Ctrl+C.
In a second terminal, use the JSONL produced by the repository's local question
generator. Each line must have `question`, `answer`, `source` and `model`. The
output directory must be new. Review any pending questions before drawing
conclusions about quality.

```sh
curl --fail http://127.0.0.1:18765/readyz
python3 audio/demo.py .local/questions.jsonl .local/speech
# Optional retrieval test after indexing that document in the local API
python3 audio/demo.py .local/questions.jsonl .local/speech-rag --api-port 18080
```

The adapter synthesizes each question, transcribes the waveform and writes the WAV
files and `report.json`. Only the transcript is sent to `/ask` in retrieval mode.
The reference stays separate for checking whether retrieved passages contain the exact
answer text. A passage hit does not establish the quality of the final answer.
Listen to `answer-1.wav` to check the spoken answer. The default mode speaks the
first reference answer, while retrieval mode speaks the first live API answer.

Word error rate is the sum of minimum word insertions, deletions and substitutions
divided by all reference words. The scorer extracts lowercase English letters and
digits, so punctuation and case differences disappear. Report both numerator and
denominator. Synthetic speech does not cover real accents, microphones or room noise.
For an independent evaluation, reserve separate reviewed documents and human speakers
who consent to recording. Report recognition errors and evidence misses separately.

## Contract and limits

The adapter uses a private generated token at `audio/.local/token`. Send it as
a bearer credential, separate from the platform API token. The script reads the
platform token from `API_TOKEN` or the root `.env` only when `--api-port` is supplied.
The client always connects to 127.0.0.1 without proxies or redirects.

| Method | Path | Request | Result |
|---|---|---|---|
| GET | /readyz | None | Model loaded and binaries located |
| POST | /speak | JSON with `text`, up to 500 characters | 16 kHz mono WAV |
| POST | /transcribe | `audio/wav`, mono PCM16 at 16 kHz, up to 30 s | JSON with `text` |

This is a serial, single-user loopback adapter. Do not publish it through ingress.
Temporary files are removed after rendering. The evaluation directory contains
the actual words and audio, so keep it private and delete it when finished.
If an OS voice is missing, install it before isolating the machine. Verify that
both the speech adapter and any inference endpoint used by the document API run
locally before using restricted documents.
