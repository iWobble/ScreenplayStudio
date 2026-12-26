# Screenplay Studio

Take a story from an idea and a screenplay to a narrated, illustrated video, in a [Marvin](https://github.com/InnerOpen/marvin) workspace. Marvin keeps the story, its cast, its lines and the approvals; Screenplay Studio is what makes them work together: a **package** of record types and workflows, **workers** that do the heavy jobs (ffmpeg, transcription, the screenplay), a **container image** that holds them, and **skills** that teach an AI assistant the format and the flow.

It is the pipeline, not any one world. A *world* (for example Storyworld, a recurring miniature cast) is just records inside it: a `world`, its actors, its stories. A world is for the AI's pictures only and is optional: a film made of screenshots, clips, terminal clips and recorded voices needs no world, actor, setting or premise.

```
idea -> screenplay (Fountain) -> Marvin records -> casting -> stills + voices -> filmstrip (approve) -> video
```

## What is here

| | Where | What |
|---|---|---|
| **Package** | `docs/screenplay-studio.marvin-package.json` | The record types (story, series, chapter, beat, speech line, actor, character, casting, voice, sound...), collections and workflows. Install it from a file in Marvin (Settings -> Automation -> Packages). |
| **Workers** | `render/` (`storyrender`), `transcribe/` (`storytranscribe`) | The job kinds: `audio-cut`, `filmstrip`, `render`, `script`, `import-beats`, `import-voices`, `transcribe`. They only reach *out* to Marvin and poll for `job` records. |
| **Image** | `docker/` | One image, `screenplay-studio-worker`, tagged with the package version it goes with, and a compose file that runs it as two containers. Published to this repository's container registry. |
| **Skill** | `skills/screenplay-studio`, `.claude-plugin/` | The Marvin flow, casting one actor across ages. Installable as a Claude Code plugin. |

## The idea in one paragraph

The story's Fountain is the one place the content is written: by you or by an AI, as one Fountain document. `import-beats` cuts it, with no AI, into chapters, beats and spoken lines (each holding its own piece of the text), and makes a Character for each speaker, a Scene for each place and a draft Sound for each sound the words call for; a re-run adds what is missing and never rewrites what exists. The Script job writes it back out as written, or complete (every detail the records hold). Casting, stills, voices, the filmstrip approval and the render follow from the records.

## Quick start

1. **Package:** install `docs/screenplay-studio.marvin-package.json` into a Marvin workspace (it creates what is missing and never overwrites). Needs a Marvin with packages.
2. **Workers:** see [docker/README.md](docker/README.md). Build or pull the image, put a workspace-pinned token in an env file, `docker compose up -d`.
3. **Skill:** in Claude Code, `/plugin marketplace add iWobble/ScreenplayStudio` then `/plugin install screenplay-studio@screenplay-studio`.

## Status

Built and used on one real story. Known rough edges: package upgrades do not change record types that already exist (a new field is added to a live type by hand); the generic Marvin worker the image is built on is a separate repository; image generation and voices go through Marvin's OpenAI Images and ElevenLabs integrations and cost credit, so every spend asks for approval first.

## Existing workspaces: untick Required

From v247 a world is optional: it feeds the AI's picture prompts only, so a film made of screenshots, clips, terminal clips and recorded voices needs no world, actor, setting or premise. A fresh install has no field that asks for a world. A package update, though, adds and replaces guided setups, workflows and views but never changes a field a record type already has, so a workspace installed earlier keeps two fields as they were. In each such workspace (Workspace settings, Content Model, Entry types, then the type; a required field shows a `*` after its type) untick **Required field** on:

1. **Actor**, the field **World (world entry slug)** (`world`). Until then an actor cannot be made without a world.
2. **World**, the field **Slug** (`slug`), if it still shows the `*` (v244 stopped declaring it required, but an older workspace keeps it): until then a world cannot be made with just a title. A world made with the guided setup is unaffected; it fills the slug in.

Save the type after each. Nothing else asks for a world: a story's, a series' and the world's other fields are optional already. The updated Narrate a story setup (its World step can be skipped), the readiness check and the import arrive with the package update and a rebuilt worker image.

## Renders are entries (v248)

Each render of a story is also kept as a `render` entry: the video file, how long it is, its quality (draft, preview, full, or a look at some beats), the package and worker versions that made it and its settings. A story gets a history of renders to open, compare and approve; its `video` field is set exactly as before. The render job makes the entry itself, in the same run, so nothing has to be switched on for a render to be kept.

To get it, apply the package update (the new Render type, a Renders list on the story (an update adds it to an existing Story type on a Marvin that adds lists; on an older one the collection shows them), the collection *Screenplay Studio: Render history*, and two manual workflows, *Screenplay: use this render as the story's video* and *Screenplay: approve this render*, which arrive switched off like every new workflow) and rebuild the worker image to v248. A worker rebuilt before the package is applied finds no Render type, says so in the job's log and renders as before; a worker not yet rebuilt makes no entries. A story rendered earlier keeps its video and has no render entries until its next render. The job still puts the story's previous video in the Trash, so an older render's file may be in the Trash (restorable for 30 days) when you want to use it again. More in `skills/screenplay-studio/references/renders.md`.

## Tests

```
cd render && uv run --with pytest --with-editable . --with-editable ../../MarvinWorker --with-editable ../../MarvinMedia python -m pytest
cd transcribe && uv run --with pytest --with-editable . --with-editable ../../MarvinWorker --with-editable ../../MarvinMedia python -m pytest
```

(`MarvinWorker` is a checkout of the generic Marvin worker next to this repository, and `MarvinMedia` one of the Media package
(InnerOpen/marvin-media), whose `mediajobs` holds the ffmpeg, audio-measure, waveform, video-describe and model helpers the render and the
transcriber use since P6.)

## Licence

MIT. See [LICENSE](LICENSE).
