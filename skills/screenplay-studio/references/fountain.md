# Writing the Fountain: from an idea to a file the import reads completely

The story is one Fountain document. The import reads it with no AI and makes the chapters, beats, lines, Characters, scenes and sounds from it, so **what is not in the file is empty in Marvin**. This page says what to write so nothing is missing. Follow it when you write a Fountain from an idea, when an AI writes it, and when you ask an AI to edit one.

## 1. Before writing: answer these

If the idea does not say, decide (or ask) before writing a line. Each answer has a place in the file.

| Answer | Where it goes in the file | Becomes in Marvin |
|---|---|---|
| Title, who wrote it, where it comes from | title page: `Title`, `Credit`, `Author`, `Source` | the story's credits, printed on the script |
| One or two sentences: what the story is about | title page: `Premise:` | the story's **Premise** (the picture workflows read it) |
| Where and when it happens, in one sentence | title page: `Setting:` | the story's **Setting** |
| Format and length | title page: `Format:` | the story's picture shape (`wide-16x9`, `short-9x16`, `square-1x1`, `portrait-4x5`) |
| Who is on screen: name, age, sex, what they are, what they wear and carry, one thing that marks them | the first action line that brings each in | a **Character** (Role holds the sentences) |
| Who only speaks (narrator, announcer) | `NARRATOR (V.O.)` cue | a voice-only Character (no picture) |
| The places | scene headings | a **Scene** per place |
| What the story sounds like | `[[Sound: …]]` notes, weather words, `~` lyrics | **Sounds** to generate or upload, an **ambience** bed per place |
| What each part is about | `= synopsis` line under each scene heading | the chapter's summary, and the setting if none is given |
| How the story is divided | `# ACT …` lines | **chapters** |

The **World** (which look and rules the pictures follow) is not in the file: choose it on the story in Marvin. The import says when it is missing.

## 2. The title page

First lines of the file, `Key: value`, one blank line after. A value that needs several lines continues on lines indented by four spaces.

```
Title: THE DEVIL'S SHOALS
Credit: Written by
Author: Jared
Source: Original story
Draft date: November 2026
Format: Short Screenplay
Setting: A pirate brigantine wrecked on a cursed reef, one stormy night.
Premise: A ruthless captain and her cabin boy survive a wreck and meet the drowned crews of every ship the reef has taken.
Contact:
    Agent: Blackbeard Literary
    info@example.com
Copyright: (c) 2026 Jared. All rights reserved.
```

`Format:` set to one of the four shapes (`short-9x16`, `square-1x1`, `portrait-4x5`, `wide-16x9`) is the story's picture shape on the **first import** (the story has no beats yet) when no shape was chosen (empty, or the form's default `short-9x16`); the import log says so. Any other value (`Format: Short Screenplay`) stays with the story's other title page entries, which the complete script writes back (v241). `Setting` and `Premise` fill the story's fields when they are empty. Without `Setting:` the import uses the first scene's synopsis, else the first place. **It never invents a premise**: with none, the import names it as missing. Keep every title-page line when an AI edits the file: they are lost easily.

## 3. Structure

- `# ACT I: THE WRECK` starts a **chapter** (use `# ACT II …`, `# ACT III …`, or numbered `## 03 The heist`). Without any `#` line the import cuts chapters by length (about 12 pages each, between two scenes), and a short script is one chapter, whose numbers turn clumsy (`00a`, `00b`…). Keep these lines in every revision.
- `## SCENE 2: THE REEF` is a label, kept as written.
- A scene heading starts a place: `INT. CAPTAIN'S CABIN - NIGHT #2#`. **It must start with `INT.`, `EXT.`, `EST.` or `INT./EXT.` (`EXT/INT.`, `I/E.` and `E/I.` work too)** (or a leading dot, `.UNDERWATER - CONTINUOUS`): `UNDERWATER - CONTINUOUS` is not a scene. Spell a place the same way each time: the same place at another hour is one Scene. The `#2#` number is optional and keeps a scene's identity through revisions.
- Under each heading write one synopsis line: `= Captain Valerie refuses to back down despite the cabin boy's pleas.` It becomes the chapter's summary.

## 4. Characters

Introduce each person **once**, in capitals, the first time they appear in the action, with their age and the sentences that say what they look like. The import copies those sentences into the Character's Role, reads the age and the sex (from the pronouns or a word like *boy*, *woman*, *lad* in them) into the Character's **Age** and **Sex** fields, and sets **Age state** (young under 30, mid under 55, old after) from the age, which picks the actor's picture of that age for the master. A Character made before these fields existed gets them on the next import, only where they are empty.

```
CAPTAIN VALERIE "THE VULTURE" VANE (40s) stands over the desk. She wears a rain-soaked tricorn hat and a long leather coat. One eye is clouded over with a cataract. She jams a compass into her belt.

CHET (20s), a young cabin boy, clutches a waterlogged logbook.
```

- Both `NAME (40s)` and `NAME, 40s,` are read. Use the first.
- Say the sex with a pronoun or a word, say what they wear and carry, and give one mark that tells them apart. **A costume the file never mentions is empty**, and the picture falls back to the actor's own clothes.
- A speaker the file never introduces gets a Character with only a name.
- A narrator or announcer is written `NARRATOR (V.O.)`; someone heard but not seen, `CHET (O.S.)`. Neither is in a picture.

## 5. Dialogue

```
CHET
(shouting over the storm)
The hull is groaning, Captain!

VALERIE
(sneers)
Drop anchor in a graveyard, boy?
```

- A cue is **all capitals, alone on its line**. **Never put a capitals line above action text:** the import makes it a speaker, and that person reads the action aloud. A sound is made only from a `[[Sound:]]` note (or `the sound of X`): a word or a line in capitals is never a sound, and a capitals line standing alone is read as action. If a line of capitals must be action, start it with `!` (`!THE PLAGUE OF THE SEA RISES.`).
- A blank line between speakers. No dual dialogue (`^`) unless two voices must overlap: `NAME ^` on the second speaker's cue, after a blank line, plays that line at the same time as the one before (v210).
- The parenthetical is the delivery note (kept with the line).
- A beat holds at most 6 lines; the next starts a new one.

## 6. Pictures, timing and transitions

- Each action paragraph is part of a **picture** (one still). Action right after speech starts a new one. A paragraph is cut after about 420 characters.
- **`===` on its own line always starts a new picture.** Use it when the camera, place or subject changes inside one scene. By default one picture is one moment, not one per sentence; to ask for more pictures, and say what each shows, use `[[Pic:]]` (below).
- A silent picture plays 4 seconds. To change it: `[[Hold: 1.5s.]]` on its own line inside that picture. A picture with speech lasts as long as the take. Put no pause after every line.
- Transitions go on their own line, in capitals, ending in `TO:`: `CUT TO:`, `DISSOLVE TO:`, `CROSSFADE TO:`. Any such line is a transition: one that names a dissolve or a fade is that, every other (`BACK TO:`, `FLASHBACK TO:`, `WIPE TO:`) is a cut with its words kept. A transition belongs to the picture that comes after it. `FADE IN:` before the first picture brings the film up from black; `FADE OUT.` after the last one takes it down to black. A transition never changes how long the film is.
- A transition's length: `[[Transition: 1.2s.]]` inside the picture it leads into (empty: the story's length, else 0.5 s).
- Something that happens at a word: a note among the words of a speech, `The hammer strikes [[Sound: clang | Camera: punch]] the wheel.` or `…in 1977, [[Pic: a small probe in dark space]] had needed…`. The voice and captions never read it; a Sound plays at the end of the word before the note, a Pic is a picture of its own that dissolves in at the word after it (v211); a Camera moves the camera there: `punch` (a quick zoom in and back; `punch 1.1`), `shake` (`shake 2`), `nudge 0.7,0.4` (a drift toward that point) (v212). Also `whip-pan left` or `whip-pan right 0.5` (a fast sweep and back), `sway` or `sway 1.5 3` (a handheld wobble: % of the frame, seconds) (v218). A Look changes the picture there for a moment (v218): `[[Look: flash]]` (`flash orange 0.6 0.4`: colour, brightness, seconds), `burn`, `dip` or `dip white 1.2` (seconds), `freeze 1`, `tint sepia` (mono, cold, warm; `tint cold 0.5 2`), `blur 0.6` (strength; `blur 2s`), `vignette 0.8 2`, `glitch`: after the kind a colour, then the amount, then the seconds, any left out, and `2s` is always seconds. `Nudge: 0.1` beside a Look moves it too. `Ring` beside a Sound (`[[Sound: thunder | Ring]]`, v225) lets a long sound play on over the pictures after it instead of holding its beat until it ends. A Mix changes the sound under the voice there (v219): `[[Mix: dead-air 2]]` (the beds, the music and the sounds go silent for 2 s, all but a Sound in the same note), `[[Mix: duck 0.3 2]]` (they dip to 0.3 for 2 s); `[[Emphasis]]` (or `Emphasis: 1.5`) shows the word after it bigger in the captions.
- A line that should start earlier or later than it falls (an interruption): `[[Nudge: -0.4]]` on its own line right before the speaker (or right under the speaker's name). Seconds; a negative nudge overlaps the line before. It fills the line's *Nudge* (v209).
- **A card in the film** (`THREE YEARS LATER`, a chapter's title, `THE END`): centred text in a paragraph of its own, `> THE END <`. It is a beat that shows the words on the story's card colour, with no picture made for it. A second centred line under the first is a sentence under the title. A speech right after it is read over the card. It plays 4 seconds, or as long as its lines; `[[Hold: 2s.]]` changes that. Centred text inside a paragraph of action is still action.
- A title over a picture: `SUPER: THE DEVIL'S SHOALS` as an action line.

### One picture per sentence, or a picture you direct: `[[Pic: ...]]`

`[[Pic: Close on the coin in her fist.]]` on a line of its own starts a new picture, as `===` does, and its words become that beat's **Shot direction**: the field the still's prompt reads as where the camera looks, which a person (or an AI) can read and edit later. `[[Pic]]` or `[[Pic.]]` starts a picture with no direction. Every other Fountain app reads it as a note and ignores it, so the file is still an ordinary screenplay anywhere else.

- Use it in place of `===`, or beside one: a Pic note and a `===` written together are one break. It may sit right above the speaker or the action of its picture, with no blank line; but leave a blank line after a speech, since a Pic note right under a speech's last line is inside the speech, and only a note.
- Right under a scene heading (or above it) it directs the scene's first picture; it never makes a picture of the heading alone. With nothing after it (before `FADE OUT.`, or at the end) it makes no picture.
- Two Pic notes with nothing between them are one picture with the first one's words; the check says the second is ignored. A Pic note inside a speech, or in the middle of a line, is only a note (the check says so too).
- Keep it to the shot: where the camera is and what the frame holds, in a sentence. The check flags one over 400 characters.
- The note stays in the beat's own Fountain text. Rewording only a Pic note is not a revision of the beat; adding or removing one moves where pictures break, as adding or removing `===` does. An import fills Shot direction on a new beat, or on one whose field is empty; one a person wrote is never written over.

A picture for each spoken sentence:

```
[[Pic: Wide on black rocks in a storm, a wave vanishing between them.]]
Black rocks break the surface like teeth.

NARRATOR (V.O.)
There was a channel through the Devil's Shoals.

[[Pic: Medium wide: a lane of dark water between two rock walls.]]
Between two black walls of rock, a lane of dark water opens.

NARRATOR (V.O.)
Wide enough for a ship.
```

Every picture is a still to make (and pay for): count the Pic notes before you bring the story in. The import's preview says how many beats it would make.

### An info card and what stays changed: `[[Info card: …]]`, `[[Changes: …]]`

Two more notes belong to the picture they sit in, wherever in its text (under its Pic note, under its action, after its speech), each on a line of its own and outside a speech. They start and end no picture, and every other Fountain app ignores them as notes.

- `[[Info card: label | title | sentence]]` is the card shown over the picture: the beat's **Info card** label, title and sentence. Any slot may be empty (`[[Info card: | Day one | The fleet is alone.]]`), but one must have words. One slot alone is the **title**: `[[Info card: 2302]]`. Two slots are the label and the title.
- `[[Changes: the lead ship's hull is scorched black.]]` is the beat's **Changes from here on**: what stays changed in every later picture.
- An import fills them on a new beat, or on one whose field is empty; a value a person set is never written over (an info card is one thing: a beat with any of its three set keeps its own). A plain card's centred words are its card, so a note does not change them.
- One with no words, in the middle of a line or inside a speech is only a note: the check says so (worth a look).
- The *complete* script writes both notes back, so it reads back as the same beats.

The card over the first picture of a chapter:

```
# Chapter 4

EXT. INTERSTELLAR SPACE - 2302

[[Info card: CHAPTER 4 | 2302]]
[[Pic: Wide on three generation ships against the stars.]]

NARRATOR (V.O.)
Three ships left the old sun behind.
```

## 7. Sound

- Name each sound yourself: `[[Sound: timber grinding against rock at 0.4s.]]` (seconds into the picture; leave `at` off for the start). Describe the **sound**, not the story: "a single sharp splash", not "Chet falls in". When a picture has `[[Sound:]]` notes, only those are made.
- Without a note, the import reads `the sound of X`, `a X sound` and a loud capitalised word, and keeps the sentence as the prompt.
- A Sound note may carry options after the words, separated by `|`: `[[Sound: keyboard-fumble | hold 4s | trim 5s | -0.5s | vol 0.7]]`. The words before the first `|` are the prompt. `+1.5s` / `-0.5s` is how long after (or before) its place it starts (like `at 1.5s`); `vol 0.7` is the **use's** volume, kept on the placement (a gain in the mix, over 1 is louder), never on the library Sound; `trim 5s` plays only that much of the take and fades it out over 1.2 s; `hold 4s` is a pause of that long at its place (see Pause) while the sound plays on; `wait` is stored on the placement (the render does not hold the film for it yet: use `hold` where the length is known); `even` and a plain `3s` are kept in the note as written. A note with options plays on over what follows (it never lengthens its beat) unless it says `wait`; a note with none is as it always was. A Sound note **after a line** is that line's: it sounds at the end of the line (a cue row on it), not from the start of the picture. Any other option is a look in the check (`sound-option`).
- Lyrics start with `~`; they become one music Sound.
- Rain, thunder, wind and waves in a place's action make its **ambience** bed. Describe the weather once per place.
- The score is a placeholder made for every story: delete it if there is none.

## 8. Notes

`[[ anything ]]` is removed before pictures, narration and subtitles, so it is safe for comments. Only `Hold:`, `Sound:`, `Pic:`, `Camera:` (among a speech's words), `Info card:`, `Changes:`, `Nudge:`, `Screen:`, `Clip:`, `Pause:`, `At:` and `Fit:` notes are acted on (a Pic note starts a picture; the last two fill the beat's info card and changes: see section 6). A note must have no blank line inside. Do not put story in a note.

### Which voice speaks

Voices are Voice records (ElevenLabs or local). A Character's voice is set in the Characters step; the import also gives a **new** Character the one Voice whose slug or speaker handle matches its name (`HAL (V.O.)` takes the voice `hal`; two voices with the same name are not guessed). A line can name its own voice in a note under it: `[[Voice: caprice.]]` (the complete script writes this, and the import reads it back into the line's `voice`). Whether a voice is spoken by ElevenLabs or by a local worker follows the voice's provider, never the script. Notes this importer does not read (`Guest`, `Start`, `Fade`, `Intro`, `Rise`, `Energy`, `Mood`, `Move`, `Enter`, `Exit`, `Clear`, `Slide`, `Keys`, `Names`) are kept as part of the beat's own text (the complete script writes each back between the lines where it stood, v241) and are not errors. A `[[Terminal: …]]` note is kept the same way but is read: the capture list lists the console output it asks for (the command, what it should show, and whether it changes anything), and until that output is a picture on the beat, a draft shows a CONSOLE OUTPUT NEEDED card for the beat.

### Video notes: `[[Screen: …]]` and `[[Clip: …]]` (v241)

A beat that shows a screenshot or a screen recording a person captures, not a picture the film draws. A Screen or Clip note on a line of its own **starts a picture** as a `[[Pic: …]]` note does (v242; in v241 one after a speech was only that line's note): write it under the picture's Pic note (the two are one picture, in either order), or alone where the screen comes in. A Screen with nothing spoken before the next scene heading is a silent beat of its own. Two with nothing between them are one picture, and the check says only the first is read (`screen-twice`):

- `[[Screen: login-page | 6s | fade | The sign-in page, with the logo. | stage: off]]`: the name the file is saved as (no extension), how long (`6s`: since v245 how long the picture is **up over the narration**, see the next section; before it, the least the beat lasts), `cut`, `fade` or `dissolve` into it, what to capture, and `stage:` (kept inside the note, read by nothing yet). Everything after the name is optional and may come in any order; a bar inside the words is written `\|`.
- `[[Clip: demo-run | start: 3s | end: 30s | cut | The pods coming up.]]`: the same for a moving clip, with its trim; it plays across the whole frame with its own sound off. A clip that gives `end:` cuts in over the narration for `end` minus `start` seconds (v245); one that gives none is a beat of its own that lasts as long as the clip.
- Read into the beat's **Capture** fields (`screen` or `clip_name`, `capture`) and its existing `hold_seconds`, `transition`, `clip_start`, `clip_end`, `clip_look` (`full`) and `clip_audio` (off), only where empty. The first Screen or Clip of a beat is the beat's; a second is a look in the check. voice-lab's `fade` is a 0.4 s cross-fade, which is Studio's `dissolve`: the word is stored as written, so write `dissolve` for the cross-fade.
- A beat with `screen` or `clip_name` is **never sent to be drawn**: the stills and beat-details workflows leave it out, and readiness counts it as waiting for its file. Its picture is the screenshot, uploaded into the beat's **Still** (a clip: **Clip**), or a library asset called `<story>-<name>` (else `<name>`) that **Screenplay: make the capture list** links.
- **Screenplay: make the capture list** writes the story's **Capture list**: each file (a name used by several beats once), its beat, what to capture, where it falls on the film once the lines are recorded, and whether it is there. A beat's `[[Terminal: …]]` notes are listed too, as console outputs to capture (the command, what it should show, and whether it changes anything).
- A **draft** shows a labelled card (SCREENSHOT NEEDED or CLIP NEEDED, the name, the words, the file name to save) for a beat whose file is not there; a **full render** stops with no still, as for any beat.
- The complete script writes the note as written while the fields still say what it says, writes it again from the fields once you change one (keeping `stage:`), and writes it for a beat you made in the form. A story brought in before v241 exports its notes as written. The checks `screen-unread`, `clip-trim`, `screen-twice` and `screen-after-speech` are looks, never errors.

#### A Screen or Clip that cuts in over the narration (v245)

`[[Screen: login-page | 12s | fade]]` means: the screenshot is **up exactly 12 seconds** from where the narration reaches it, **over** the narration, and then the picture that was there before it **returns**. It is not a beat of its own that holds the film still for 12 s, so it adds no time: the beat lasts only as long as its words (a silent screen: none) and the film is shorter by the seconds the screen used to hold. `fade` and `dissolve` are a cross-fade of 0.4 s each way (the beat's **Transition length** sets it; never more than half the time the picture is up); `cut`, or no word, is on and off at once. A screen still up when the last word is done holds the film until it goes. Two screens that come in within 0.6 s of each other hand over, the first staying until the second is fully in. The picture is fitted **inside** the frame on the story's card colour and does not move (a wide screenshot has bars above and below it in a tall film, and nothing is cropped); a clip is trimmed by `start:` and `end:` and plays without its own sound.

- It is the beat's **Cut in over the narration** box (`cut_in`), ticked by an import for each Screen or Clip note that gives its seconds, on the beats **it makes**. A story brought in before v245, or brought in again with *refresh*, keeps its beats exactly as they are; an import never changes the box on a beat that exists.
- **Screenplay: make this story's screens cut-ins** (job `cut-in-screens`) moves a story already brought in over: every screen or clip beat that says its seconds, has no value in the box yet and has something before it gets it ticked, and the job says what it did. The first beat of the film, the first of a chapter and the beat after a title card have nothing to cut over and stay beats of their own (a render says so when one is ticked). A beat whose box a person switched off is left alone. **Screenplay: put this story's cut-ins back as beats of their own** takes the tick off every beat of the story. Both workflows arrive **switched off** after a package update: switch each on once under Automation → Workflows.
- To keep the **old behaviour** (the screen is a beat of its own and holds the film for its seconds): untick the box on the beat, or run the second workflow for the whole story; to have an import make beats of their own, write the note with no seconds (the beat then lasts 4 s, or its clip's length) or untick afterwards. The exported script is the same either way: the note is written as written.
- Not used on a cut-in: the beat's camera move, looks, overlay, ambience and music level (the picture under it carries on); a clip's own sound. The Timeline in Marvin draws a cut-in from the same numbers once the view names `cut_in` (this package's view does).

#### Timing notes: `[[Pause: 3s]]`, `[[At: 1:30 | Label]]`, `[[Fit: 5s]]` (v242)

- **Pause** is silence at its place, read into fields the render and the Timeline already know: before a speech it is added to that line's **Nudge** (with its own `[[Nudge:]]` note; the lines after follow it, up to 10 s); after the last speech of a picture it lengthens the beat's **tail** (the story's line tail, else 0.35 s, plus the pause); in a picture nobody speaks in it is the **hold** (at least that long). A Sound note's `hold 4s` counts the same way.
- **At** under a scene heading is the beat's **Planned start** (`1:30` is 90 s). The film does not change: **Screenplay: check a story is ready** and the capture list say how far each beat falls from its plan once the lines are recorded.
- **Fit** right after a line is that line's **Fit to**. It is kept and written back; the render does not speed up or pad a take to it yet, and the readiness check says when a take is longer.
- The complete script writes each as written while the field says the same, again from the field once you change it (a Pause is written as written and the Nudge note holds only what the pauses do not cover), and for a story brought in before v242 as before. A note that gives no time (`[[Pause: a while]]`, `[[At: the docks]]`) is only a note, and a look in the check (`pause-value`, `at-value`, `fit-value`; `fit-nowhere` for a Fit with no speech above it).

#### Terminal notes: `[[Terminal: …]]`, `[[Clear]]`, `[[Slide: …]]`, `[[Keys: …]]`, `[[Names: …]]` (v246)

A terminal beat is a beat whose picture is a video of a terminal: commands typed on cue and the output each one shows. **Nothing typed is ever run**: the output is a text file somebody captured (and masked), and the video is drawn from it by the terminal worker of the *Screenplay Studio: terminal clips* package.

- **Where the notes stand**: right after the line they go with, as voice-lab writes them. `[[Terminal: kubectl get pods -n {NS} | +4s | save: pods | expect: every pod ready | mutates]]` types the command so its Enter lands 4 s after that line starts, and shows the captured output saved as `pods` (`mutates` says it changes something, so a person runs it only where that is safe; `derived` and `note:` are kept). `[[Clear: +1.5s]]` clears the screen (a clear also starts a new piece of the clip), `[[Slide: overview.txt | +1.5s]]` clears and shows a text slide, `[[Keys: Ctrl+C | +0s]]` presses Ctrl+C, Enter or Ctrl+L. A bar in a command is written `\|`. `[[Names: NS=demo | N= -n demo]]` anywhere on a line of its own gives the commands their `{NS}` and `{N}` (a value that starts with a space keeps it). A note above a beat's first line counts its seconds from the start of the beat's picture (the check says so).
- **Typed**: the import reads them into the beat's **Terminal steps** (`terminal_steps`, in the terminal worker's own format, each step saying which line it follows and the offset) and the story's **Terminal names** (`terminal_vars`), only where empty; a beat with no such note gets no field at all. After that the field is yours, and the script is **not** rewritten from it: both exports still write the notes as written, in order. A revision that rewords a beat moves steps nobody edited; a change to a note alone does not reach a beat already made (empty the field and refresh to take the script's again).
- **A beat with steps is never sent to be drawn**: the stills and beat-details workflows leave it out and readiness counts it as waiting, first for its console outputs and then for its clip. A draft shows a labelled card (CONSOLE OUTPUT NEEDED, with each command and the file to save; then TERMINAL CLIP NOT MADE YET) until the clip is there.
- **Console outputs**: **Screenplay: make the capture list** lists each command's output (`<save>.txt`) and each slide (`<name>.txt`) with its status, then what is still missing. A text file in the library called `<story>-<name>` (else `<name>`), UTF-8, with its colours kept, is put into the beat's **Console outputs** (`terminal_outputs`) when it passes the **secret check**, and two of one name are reported, never guessed.
- **The secret check** refuses (file and line, never the value) a private key block, an `Authorization` or bearer value, a JWT (`eyJ…`), a hex or base64 run of 32 or more characters, `password=`, `token=`, `secret=` or `api_key=` with a value, an AWS or Google access key, and any word on the story's **Mask words** (one per line: an internal host, a customer). Digests after `sha256:`, container ids after `containerd://`, a 40-character commit id after `commit` or `revision`, and a path are let through, as is a masked value (`****`, `<redacted>`). It is a net under masking, not instead of it: mask the output where it is captured.
- The checks `terminal-unread`, `terminal-head`, `terminal-key` and `terminal-secret` are looks, never errors.
- **Making the clip** is the terminal package's job (workflow *Make this story's terminal clips*, which arrives switched off like every new workflow: switch it on from the package page, with the terminal worker running). It needs the lines recorded, so the film's seconds are known, and puts the clip into the beat's Clip with the full look and no sound.

### What the *complete* script carries back (v204)

The *complete* script (Make the script, version complete) is made from the records and drops nothing the import was given:

- Your own notes come back where you wrote them: those under the title page (`[[Production: …]]`, `[[Visual style: …]]`, `[[Continuity: …]]`, `[[Timing: …]]`) after the title page, and each note in a picture (`[[Sentence: …]]`, `[[Silent on purpose: …]]`, `[[One picture: …]]`, a comment) in the same picture, above its Pic note, right under it, or after its lines, in the same order. A note inside a speech is the line's and is not carried. The notes the export writes itself (Pic, Beat, Scene, Ambience, Info card, Changes, Hold, Sound) are written from the records, never twice.
- A note between two lines (a `[[Terminal: …]]` after the first, a `[[Fit: 3s]]` after the second) comes back between them, after the line it followed; notes under the picture and above the first line stay there (v241). A beat whose lines hold no text of their own (made before they did, or in the form) writes them after its last line.
- A picture with a `[[Pic:]]` note has no `===` above it: the note starts the picture. A picture without one keeps its `===`.
- It reads back what it wrote: a scene's Place, Light, Set dressing and Continuity from `[[Scene <name>. Place: …. Light: …. Set dressing: …. Continuity: ….]]` (the scene the note names only), and a beat's Focus and Expression from `[[Beat NN. … Focus: …. Expression: ….]]`, both as the export writes them (each part once, in that order; otherwise the check says the note is not read). A new scene or beat takes them; one that exists only into an empty field, never over one a person set.
- Not read back yet: a beat's Camera, Cast and Note, and a scene's ambience level, from those notes; a field that had no final full stop comes back with one.

## 9. A skeleton

```
Title: …
Credit: Written by
Author: …
Source: …
Draft date: …
Format: …
Setting: …
Premise: …

# ACT I: …

## SCENE 1: …

EXT. PLACE - NIGHT #1#
= One sentence on what this scene does.

Establishing action in one or two sentences. NAME (30s), what they look like and wear.

[[Hold: 2.5s.]]

===

NARRATOR (V.O.)
One spoken line.

NAME
(how it is said)
Their line.

CUT TO:

INT. ANOTHER PLACE - CONTINUOUS #2#
= …

…

FADE OUT.
```

## 10. Check before you hand it over

1. Title page has Title, Credit, Author, Source, Draft date, Format, **Setting** and **Premise**.
2. Every `#` act line is there; every scene heading starts INT./EXT. and has a `=` synopsis.
3. Every person is introduced once, in capitals, with age, a sex word or pronoun, clothes and a mark.
4. No capitals line stands above action; no heading lacks INT./EXT. (the import's report, under **Check:**, names each such line by its number and says how to fix it: a capitals line alone or ending in a full stop is read as a speaker, so start it with `!`; a place-and-time line without INT./EXT. is not a scene)
5. Every silent picture that should not be 4 seconds has a `[[Hold:]]`; every sound that matters has a `[[Sound:]]`.
6. A page break `===` sits wherever the picture must change.
7. **Check it** (next section), then run the import as a **preview**: it reports chapters, beats, lines, Characters, scenes, sounds, and, when some beat is one the AI will draw, what the story still lacks (World, Setting, Premise; a film of screenshots, clips and terminal beats lacks none), before anything is made.

## 11. Editing a Fountain with an AI

Give the AI this page and say: *keep every title-page line, every `#` act line, every `=` synopsis, every scene number, and every paragraph and line you were not asked to change, word for word*. Unchanged paragraphs keep their picture and recording when the revision is checked; reworded ones are flagged. Ask for the whole file back, as plain text, then make a **Revision** in Marvin: *check* it, read the report, *apply* it. For a rewrite where little of the old text is left, set the revision to `replace`.

## 12. Check it before it is read

The import reads a Fountain the way the format says, and a slip in the writing is not an error to it: a speaker in lower case is action, a note left open is ignored, two scenes with one number are one, a transition without its colon is a line of the story. Each reads fine and means something else. **Check the Fountain** finds those before anything is made, each with its line and what to write, and costs nothing: it reads the text only.

- **In the Narrate a story setup:** the step *Check the Fountain*, before the split; its report shows under the button. It writes the report in the story's **Fountain check**. Nothing needs approving. An uploaded file can be read on *Story details* (*Read the file*, under the file, with the report's line numbers; the address `#L17` opens it at line 17) but not edited in Marvin: fix it where it came from, then choose or upload it again under *Fountain file* and check again.
- **From the command line, no Marvin needed:** `python -m storyrender check file.fountain` (or `-` for standard input; `--json` for data). It prints what it found, its first line saying whether the import would stop or go ahead, and exits 1 when the import would stop. In the worker image: `docker run --rm -i screenplay-studio-worker python -m storyrender check - < file.fountain`.
- **Through Marvin** (the Marvin CLI, the web app, or an AI over MCP): run the workflow *Screenplay: check some Fountain text* with the text, or *Screenplay: check the Fountain* on a story; both make a `job` of kind `check-fountain` (also queued directly: `args.text`, `args.asset`, or `args.story`). The job's `result` holds `errors`, `looks`, `import_stops`, `report` and `findings`. **An AI writing a Fountain should check it this way before handing it over, fix every error, and check again until there are none.**
- **The import itself** stops on the serious ones (a speaker in lower case that is also written in capitals elsewhere, a note or a bracket left open, a scene number used for two places, a transition with no colon, a Hold or Sound time that is not a number, a section with no title, a heading with no place) and lists them. A preview (dry run) and a revision check only report. To go on anyway, run the import with `accept_errors: yes`. The capitals warnings (a lone line in capitals, a heading with no INT./EXT.) were warnings before and still are: the report lists them, every one, under *Worth a look*.
- **Worth a look, not mistakes:** no title page, no Setting or Premise, a one-word lower-case line above a sentence (a speaker?), a speaker spelled almost like another, characters you cannot see that change how a line reads (a direction mark or a control character; a non-breaking or zero-width space is read as the space it looks like), a stray `===` or `]]`, `>centered<` text (alone it is a plain card, which may be what you want; inside a paragraph it is action).

