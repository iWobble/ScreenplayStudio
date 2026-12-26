---
name: screenplay-studio
description: Run Screenplay Studio, the story-to-narrated-video pipeline built on a Marvin workspace. Use for writing a Fountain screenplay from an idea so the import reads all of it, for cutting a Fountain screenplay into chapters, beats, characters, scenes and sounds in Marvin (import-beats, Refresh), chapters and episodes of a series, casting actors who play one person at several ages (views tagged age-young, age-mid, age-old, make-master), transcribing a recording as the start of a script, the filmstrip approval and the render job, and running or debugging the workers and their container image.
---

# Screenplay Studio

Screenplay Studio is the pipeline, not any one world. A **world** (Storyworld is the first; another could be anything) is just records inside it: a `world` entry, its actors, its stories. This skill covers the pipeline; a world's own skill covers its look and its cast.

**A world is for AI pictures only, and it is optional.** A film made of screenshots, clips, terminal clips and recorded voices needs no world, no actor and no story setting or premise: it can be written, imported, recorded, captured, rendered and checked with none. The world's premise and style rules, a story's setting and premise, and a Character's actor and master picture feed the AI's picture prompts, so the readiness check and the import ask for them only when some beat is one the AI will draw (not a plain card, a Screen or Clip, or a terminal beat). In **Narrate a story** the World step can be skipped; Casting call and Open call are for stories whose pictures the AI draws.

**In a Marvin workspace the records are the source of truth.** Read references/marvin.md first: what each record holds, the workflows, and the stages from idea to video. Then references/recent.md for what was added later (v230 on), references/recent-middle.md for v199 to v229 (a picture you direct, cues and looks on words, sound beds, the timeline, takes and local voices, terminal and screen beats, the capture list), and references/recent-older.md for v128 to v198 (the readiness check, batch approvals, Fountain checks, the story's ambience bed, recording by character).

- **Writing a Fountain from an idea (or asking an AI to):** read references/fountain.md first. It lists what to decide before writing, the title page (including `Setting:` and `Premise:`), the structure, how to introduce each character, dialogue, pictures, timing, sound and notes, a skeleton, and a check to run before importing. What the file does not say is empty in Marvin.
- **Cutting a Fountain into beats:** the story is one Fountain document (written by you or by an AI) in its Fountain field. The import cuts it with no AI: a `#` section line is a chapter, a scene heading with its first action is a picture, each further action is another, a page break (`===`) always starts a new picture, and each speech is a spoken line. It also makes a Character for each speaker, a Scene for each place and a draft Sound for each sound the words call for. A beat is one picture with its words and sounds, the same as a shot-list row, not a plot beat.
- **One place to edit:** the story's Fountain. Bring it in again after changing it (Refresh adds, updates what nothing has been made from, moves what is gone to the Trash, keeps and flags anything with a picture or recording). The Script job with *version: complete* writes the records back out as a Fountain, and *written* writes the Fountain as it was written. To start over instead, *Clear what the import made* (`screenplay-clear-story`) counts what the import made, then an admin moves it to the Trash or deletes it for good; then import again.
- **Renders:** each render is also an entry (a history of files, versions and settings, to approve or to use as the story's video): read references/renders.md.
- **Casting:** read references/actors.md. One actor can play the same person at several ages; tag the actor's views `age-young`, `age-mid`, `age-old` and give each Character an Age.
- **Workers:** one container image, `screenplay-studio-worker`, tagged with the package version it goes with; see docker/README.md in the repository. A queued job that nobody picks up usually means no worker offers its kind: check Settings -> Workers.

Rules that cost time:
- Preview first (`import-beats` and `render` accept a preview), and say what was done in your own words, not only what a job logged.
- Anything that spends credit (images, voices) is asked about first; nothing is published without the author's approval.
