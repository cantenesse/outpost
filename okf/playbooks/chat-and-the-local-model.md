---
type: Playbook
title: Chat and the local model
description: What does chat send to the language model, how do I pull the Qwen model into the ollama service or pick another size, and how do I check by hand that the model answers and changes devices as R43 to R48 require?
tags: [playbook, chat, ollama, qwen]
generated: { by: claude-code/claude-opus-5-5, at: '2026-12-23T15:30:00Z' }
status: draft
stale_after: '2027-06-30T00:00:00Z'
---

# What chat sends to the model

Everything stays on the machine: the `api` posts to the `ollama` service at `CHAT_MODEL_URL`
(PLAN-0001 Q3). Each question sends:

- the fixed system prompt in `backend/app/chat/service.py` (`SYSTEM_PROMPT`);
- the text of the last 8 chat messages (alerts, questions, answers), without their sources;
- the question, prefixed with the current time in `TZ`;
- the tool definitions in `backend/app/chat/tools.py` (`TOOL_SCHEMAS`);
- then the JSON each tool returned: device names, states, IP and hardware addresses, makers,
  reported names, outage times, Activity entry details, check times. Device notes are never
  sent.

The "From:" line is built by the server from the records the tools returned, not from the
model's text. A turn whose tools returned nothing gets the fixed cannot-answer reply.

# Pull the model

The dev stack starts `ollama` with an empty `ollama-models` volume. Chat answers 503 ("the
chat model qwen3:8b is not installed; pull it with …") until the model is pulled:

```
make up
docker compose exec ollama ollama pull qwen3:8b     # about 5 GB, once per volume
docker compose exec ollama ollama list
```

`make reset` deletes the database volume, not `ollama-models`; `docker compose down -v`
deletes both.

Docker on macOS gives the container no GPU, so `qwen3:8b` can take most of a minute to answer.
To try a smaller size, pull it and start the stack with it; no code changes:

```
docker compose exec ollama ollama pull qwen3:4b
CHAT_MODEL=qwen3:4b make up
```

`CHAT_TIMEOUT_SECONDS` (default 120) is how long the `api` waits before answering 503.

# Check R43 to R48 by hand

The tests replay fixed tool calls and never run the model. On the host that runs outpost,
with the model pulled and the dev seed (or real devices), ask each of these in chat and
confirm the result:

| Ask | Expect |
|---|---|
| what is down? | The Down devices by name; "From:" links the device records and the latest check. |
| has the printer been down before? | Outage count and times; "From:" links "N outages recorded for Office printer". |
| what joined today? | New devices; "From:" links Activity entries. |
| which device is 192.168.1.42? | The device; "From:" links its page. |
| how much data did the NAS use? | "I cannot answer that…", no "From:". |
| name the esp device Garage sensor and watch it | Name, Review and Alerts before and after, Undo, "Changed from chat" in Activity. |
| stop watching the camera (two cameras) | Both listed, "I have not changed anything yet"; picking one changes only it. |
| remove the printer | "Chat cannot remove a device…" with a link to its page; nothing removed. |

A size that picks the wrong tool or answers without one fails this check: try a larger size
through `CHAT_MODEL`.

Small sizes do choose between devices on their own: `qwen3:4b` answered "stop watching the
camera" by calling `find_device("camera")`, seeing two, and then `set_watched` on one. The
write tools refuse that: when a read in the same turn found several devices and the write names
one Chris did not name in his message, the answer lists the matches and changes nothing.

Asked the same thing twice, `qwen3:8b` repeated its earlier answer, old numbers included, without
calling a tool, and the answer was refused for having no records. When the first reply calls no
tool, the question is now sent once more with an instruction to look it up, and refusals are left
out of the history the model sees.

# Troubleshooting

- **503 "the chat model answered 500 (… unexpected EOF)"**, or `llama-server process has
  terminated: signal: killed` in `docker compose logs ollama`: the model ran out of memory.
  `qwen3:8b` needs about 6 GB free in the Docker VM and `qwen3:4b` about 3.5 GB. Raise Docker
  Desktop's memory limit, or use a smaller size (`qwen3:1.7b`) through `CHAT_MODEL`.
- **The first answer takes minutes**: Ollama loads the model on the first question and unloads
  it after 5 idle minutes. On a CPU-only VM, `qwen3:4b` took about 2 minutes to load and 20 to
  50 seconds per model call afterwards; a question makes two or three calls.
- **The answer starts with the model's reasoning**: Qwen3 can send it even with
  `think: false`. `without_thinking` in `service.py` drops everything up to the last
  `</think>`; a model that marks reasoning differently needs a change there.

# Related

- [outpost architecture](../architecture.md) — Chat and Undo
- [Local development](local-development.md)
