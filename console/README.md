# Local evidence console

A single-user interface for asking questions, inspecting retrieved passages and
reviewing training examples. It runs on the same machine as the API and does not
need a frontend build or external assets.

## Start

From the repository root, bring up the document API and index the operations
runbook. The audio adapter and local question generator are optional for text
queries.

```sh
# After starting the document stack
python3 scripts/ingest.py docs/operations.md
# In a separate terminal for the speech features
./audio/run.sh
# In another terminal for the user interface
python3 console/serve.py
```

Open [the console](http://127.0.0.1:18110). On load it submits a question about
the first cluster installation to the configured API. The result is retrieved
live. If the collection is empty, open **Documents**, choose **Index document**
and ask again. Queries search all documents in this deployment.

| Setting | Default | Purpose |
|---|---|---|
| `--port` | 18110 | Console, bound to 127.0.0.1 |
| `API_PORT` | 18080 | Local document service |
| `AUDIO_PORT` | 18765 | Local speech adapter |
| `OLLAMA_URL` | http://127.0.0.1:18434 | Local model service |
| `SYNTH_MODEL` | policy-writer | Ollama model for questions |

## Workflow

1. **Ask** reports the answer mode, response time, and original text for each
   retrieved passage. Check the passages independently. A retrieved passage can
   be relevant without supporting every claim. Recent answers stay in the current
   page's memory.
2. **Transcribe audio** accepts a browser-decodable recording up to 30 seconds
   and 10 MB. The browser sends a mono PCM waveform to local Whisper. Review the
   transcript before submitting. **Read aloud** speaks up to 500 characters.
3. **Documents** opens the checked-in runbook by default. You can load another
   UTF-8 file or paste text. Indexing persists text in the platform database.
   Selecting a file alone does not start indexing.
4. **Q&A lab** uses the open document, independently of indexing, to produce up
   to five candidate questions from the first 32 lines. The same grounding checks
   and source checksums as the CLI apply. Check each reference manually, select
   approved rows, then export the JSONL for evaluation. Use the CLI for longer
   documents. Editing the source clears the current review.
5. **Runtime** reads `/livez`, `/readyz`, the API process's Prometheus metrics,
   the speech readiness route and local Ollama tags. A registered model can
   still fail at inference time. These measurements describe the responding
   services, not every pod. Use kubectl and Prometheus for cluster-wide health.

## Safety boundary

Keep this development tool on a trusted single-user workstation. Its Python
process reads the platform API token from the environment or root `.env` and
the speech token from `audio/.local/token`. Neither is embedded in browser
assets. The server checks the Host and Origin, requires a custom header on POST,
uses fixed paths and rejects cross-origin browser requests. These controls do
not authenticate other programs on the same machine. Never put this console
behind a public ingress, proxy, or tunnel. Check the document API's downstream
model configuration before indexing confidential text. Stop with Ctrl+C.

Run `python3 -m unittest discover -s console` for the local boundary checks.
