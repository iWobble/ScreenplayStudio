"""ElevenLabs' voice list → Marvin `voice` records. The pure parts: what a listed voice becomes (its slug, one-line summary and tags),
and which listed voices are new. The job (`import-voices` in jobs.py) does the calling, downloading and writing."""

import re

LABELS = ("gender", "age", "accent", "descriptive", "use_case")  # ElevenLabs' labels, which become tags


def short_name(name: str) -> str:
    """"Roger - Laid-Back, Casual, Resonant" → "Roger"."""
    return re.split(r"\s[-–]\s", name or "")[0].strip() or "voice"


def slug_for(name: str, taken: set[str]) -> str:
    """`voice-roger`; a second Roger is `voice-roger-2`."""
    base = "voice-" + (re.sub(r"[^a-z0-9]+", "-", short_name(name).lower()).strip("-") or "voice")
    slug, n = base, 1
    while slug in taken:
        n += 1
        slug = f"{base}-{n}"
    return slug


def tag_name(value: str) -> str:
    return re.sub(r"[_\s]+", "-", str(value).strip().lower())


def tags_for(labels: dict | None) -> list[str]:
    """The voice's labels as tags, without repeats, in a stable order: male, middle-aged, american, deep, narrative-story."""
    labels = labels or {}
    return list(dict.fromkeys(tag_name(labels[k]) for k in LABELS if labels.get(k)))


def summary_for(labels: dict | None) -> str:
    """"Male, middle-aged, american; conversational, classy": who it sounds like, then what it suits."""
    labels = labels or {}
    who = ", ".join(str(labels[k]).replace("_", "-") for k in ("gender", "age", "accent") if labels.get(k))
    suits = ", ".join(str(labels[k]).replace("_", " ") for k in ("use_case", "descriptive") if labels.get(k))
    if not who:
        return suits.capitalize()
    return who[:1].upper() + who[1:] + (f"; {suits}" if suits else "")


ENGINE_FIELDS = ("voice_id", "category")  # what an engine says about a voice that is its own business: the id it knows the voice by, and its kind of voice


def engine_info(entry: dict, engine: str = "elevenlabs") -> dict:
    """What `engine` keeps about a voice record: `metadataJson[engine]` = {voice_id, category}. The voice form holds nothing of any one engine,
    so a second engine only adds its own key beside this one. A voice from before (v251 and earlier) kept both as fields (`elevenlabs_voice_id`,
    `category`) until it was moved, so those are read when the metadata has none."""
    meta = entry.get("metadataJson") if "metadataJson" in entry else entry.get("metadata_json")
    kept = (meta or {}).get(engine)
    kept = kept if isinstance(kept, dict) else {}
    data = entry.get("dataJson") or {}
    before = {"voice_id": data.get("elevenlabs_voice_id"), "category": data.get("category")} if engine == "elevenlabs" else {}
    return {k: str(kept.get(k) or before.get(k) or "") for k in ENGINE_FIELDS}


LOCAL = "local"
ELEVENLABS = "elevenlabs"


def engine_of(data: dict) -> str:
    """What speaks a voice: `local` (this workspace's voice worker) or `elevenlabs` (its connection), from the voice's one `engine` field. A voice
    with none is an ElevenLabs voice, as it always was. A voice from before v253 said it in `provider` (and `engine` was the local model's name,
    `chatterbox`): those read as before until the voice is moved."""
    engine = str(data.get("engine") or "").strip().lower()
    old = str(data.get("provider") or "").strip().lower()
    if engine in (LOCAL, "chatterbox") or (not engine and old == LOCAL):
        return LOCAL
    return engine or old or ELEVENLABS


def new_voices(listed: list[dict], known_ids: set[str]) -> list[dict]:
    """The listed voices Marvin has no record of yet (matched by ElevenLabs voice id), in the order listed."""
    return [v for v in listed if v.get("voice_id") and v["voice_id"] not in known_ids]


def listed_in(listing: object) -> "list | None":
    """The voices a job was handed (`args.listing`): what the ElevenLabs integration's list-voices action answers, `{voices: [...]}`, or the same inside
    `{ok, result: {...}}` as the integrations API wraps it. None when there is no usable list (nothing given, or a template left unfilled), so the job
    asks the integration itself; an empty list is an answer (a key with no voices)."""
    if not isinstance(listing, dict):
        return None
    inner = listing.get("result")
    for holder in (inner if isinstance(inner, dict) else None, listing):
        if isinstance(holder, dict) and isinstance(holder.get("voices"), list):
            return holder["voices"]
    return None


def search_term(raw: object) -> str:
    """The optional search from a job's args: blank, missing, or a template left unfilled ("${inputs.search}") is no search."""
    text = str(raw or "").strip()
    return "" if text.startswith("${") else text
