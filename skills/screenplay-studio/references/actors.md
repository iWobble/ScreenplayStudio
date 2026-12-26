# Actors, characters and casting

Casting is for stories whose pictures the AI draws. A film of screenshots, clips, terminal clips and recorded voices needs no actor and no world: give each speaker's Character a voice directly (the import links a voice named for the speaker), and the readiness check asks for an actor and a master picture only when a beat is one the AI will draw.

Three records, kept apart. An **actor** belongs to the *world's troupe* (its `world` is optional; the base sheet and the style a sheet is made with come from it): the look that stays the same in every role. A **character** (`cast-member`) is that actor in **one story**: a role, a costume and props. A **casting** is the search for who plays a role: the candidate actor, how well they fit, a screen test, and whether they were chosen or passed. The same actor can play a different character in the next story. A peg leg or a false beard is a costume or prop of the character, not part of the actor. The narrator can be a **voice-only** character with no picture.

## Bases belong to the world

A *base* is the general figure an actor is made from: proportions and silhouette. A world lists its bases in its `bases` field, each with a base sheet picture (`base_sheets`). Add a base only when making an actor from another one would look wrong (a different body, not a different person). Age within a base is the actor's business. An animal is a base of its own (`dog`): its sheet is three views in a row, not four, and its coat goes in `look` and its markings in `distinguishing_features` (hair, skin tone and wardrobe do not apply). *Make an actor's sheet* draws either from the world's base sheet, the asset `<world>-base-<base>` (see recent.md, v182).

## The actor record

Fill the `actor` fields from the actor's picture and the brief. Leave a field empty rather than guess; an age is a proposal until the author confirms it.

| Field | What goes in it |
|---|---|
| `title` | the actor's name (the slug is the name in lower case) |
| `world` | the world's slug (optional: an actor's sheet is made on the world's base sheet, so only an actor to be drawn needs one) |
| `base` | one of the world's bases |
| `presence` | `on screen`, or `voice only` for a voice actor (no picture; use a shared featureless placeholder as the `general_view`) |
| `age` | years, only when set |
| `build`, `hair`, `skin_tone` | one line each. Skin tone describes the artwork, not ethnicity |
| `look` | the general look: the face and manner that stay the same |
| `distinguishing_features` | what picks them out in a lineup (a beard, an earring, a hairstyle). Not costume |
| `baseline_wardrobe` | what they wear in the plain sheet. A role's costume replaces it |
| `general_view` | the actor's sheet picture |
| `age_views` | more pictures of the same person at other ages (see below) |
| `voice`, `voice_sample` | their default voice (a voice record's slug) and a clip to hear it |
| `status` | `draft` until the sheet is approved |
| `notes` | anything else that is established |

Do not put story role, family relationships or personality on the actor from how they look. Only established facts are recorded.

**Name the picture file for the actor** (`Nell.png`, not `image-3.png`): in Marvin, "Create entry from asset" turns the file name into the actor's name and slug.

## A paid sheet (Screenplay: make an actor's sheet)

A person's sheet is one landscape picture (1536x1024): four full-length views of the actor side by side in one row, front, three-quarter, right-side profile and back, soft ground shadows on plain warm cream, no text; an animal's is three views in a row. It is made from the world's base sheet (proportions), `style_actor`'s sheet (the finish only: flat matte shapes, dot eyes, a tiny smile; never that actor's face, hair, skin, clothes or colours) and a picture of this person for the face, hair and build, never its clothes: the `source_picture` input when given (a face crop), else the actor's own `general_view` (an uploaded picture: the new sheet keeps that person and only fixes the layout and finish), else its first `age_views` picture, else none. Before paying for it fill `age`, `build`, `hair`, `skin_tone`, `look` and `baseline_wardrobe` (and `distinguishing_features` if there are any): an empty field is sent as "not specified: choose something plain that differs from the style actor", so the model chooses for you. Open call's *Check the troupe* lists *Fix before making the sheet* lines for a person actor with no Age, Hair, Skin tone or Baseline wardrobe. The picture is shown in the Keep question and becomes the actor's `general_view` only on Keep; a Redo, a skip or a no leaves the actor as it was, its own picture still attached.

## The character record

A character is made from an actor, not from scratch. Fields: `story`, `actor` (the actor's slug), `role`, `speaker` (the one-word name its speech lines use as the cue in the Fountain), `presence`, `age_state` (young, mid, old), `costume`, `props`, `rules` and `master` (the approved picture). Stills attach the approved master, so an unapproved master blocks them.

**`rules`** is what must hold in every picture of this one character (which side a peg leg is on; that the face matches the same person at other ages). The world holds only the style, so a rule about one person lives here; the still and master workflows put each character's costume, props and rules into the prompt.

## The casting record

`story`, `role`, `character`, `actor` (the candidate), `state` (what the role needs at that point), `fit` (why this actor does or does not fit), `status` (`considering`, `auditioned`, `chosen`, `passed`) and a `screen_test` picture. Search the troupe on the hard fields (presence, base, age range) first, then judge look and voice by eye and ear and write the verdict in `fit`. A role that fits nobody is a gap: make a new actor.

The **Casting call** guided setup (Setups) walks it for one story: pick the world and the story, list the roles (the characters), look through the troupe, shortlist actors for a role (each shortlisted actor is a casting record, with a note on the fit and an optional screen test; mark one Chosen and the others Passed), give the role to the chosen actor with the age and the costume and props, then the role's master picture: an AI writes the prompt from everything known about the role (you read and edit it, it is kept on the role as Master prompt), the picture is made from exactly that prompt, or you upload one made elsewhere (made there it starts from the actor's pictures tagged for the role's age, so tag one `age-young`, `age-mid` or `age-old` first; uploaded it is one you made outside, for example from a prompt the Storyworld characters skill wrote), and approve it. Do the next role by picking it again. The Open call scouts the troupe first; Narrate a story brings in the script and beats.

## Reading what is in Marvin

`marvin platform entries get <slug>` returns an actor's or character's fields and its attached pictures with their URLs. Download the picture to attach it as a reference; do not describe it from memory.

## One actor, many ages (views tagged by age)

An actor has **Views at different ages** (`age_views`): as many pictures of the same person as you like, at other ages and angles. In the Assets library tag each one **`age-young`**, **`age-mid`** or **`age-old`**, and `face-closeup` or `profile` where it is one. A Character (`cast-member`) has an **Age** (`age_state`: young, mid, old). The **`screenplay-make-master`** workflow reads the Character's actor, collects up to four of the actor's pictures tagged for that age, and makes the master from them, the costume and props, and the world's style: it asks before spending image credit, then Keep or Redo, and Keep approves the master.

Rules that keep one man one man across 18, 30 and 52: put the features that never change (brow shape, nose, jaw, a scar, the hair parting) in `distinguishing_features` and keep them in every version; make the young and old masters early and approve them as a pair, side by side; a still takes the approved master, not the raw views (the plain actor sheet fights the costume), except a tagged `face-closeup` when a shot is a reuse of a face. A story that shows the same person at two ages has two Characters pointing at the same actor.

## Writing a master prompt

The **master** is one reference portrait of a character: the actor, as this role, at this age, in this costume. Every still takes it, so the prompt has to pin down the person and the costume, and leave the story out. The image model gets the actor's picture(s) with the prompt; the prompt says what to keep from them and what to change.

1. **Open with the references.** Say the attached picture(s) show the same person and that their face, head shape, eyes, brows, nose, jaw, hair colour and build stay exactly as shown, at the age of the role.
2. **The person.** Age, build, hair, skin and the features that must always be kept, from the actor's sheet. Use the sheet's own words (for example a minimal face with small dark ovals for eyes). Do not infer ethnicity, gender or personality from hair or clothes.
3. **The costume.** Every piece, with colour, material and where it sits, from the character's costume. Say which side something is on when it matters (a ring on the left hand, a cutlass on the left: do not mirror).
4. **Props.** Only what the character wears or holds. Furniture, animals, the place and the weather belong to the stills, not the master.
5. **Pose and frame.** One full-body three-quarter portrait, standing relaxed, on a plain neutral background in even soft light, nothing else in the frame.
6. **The world's style.** Carry the world's style rules: soft, matte, hand-painted miniature rendering, never photographic; heads large and rounded; each hand four fingers and a thumb, never added or dropped; no readable text or writing anywhere.
7. **The character's rules** hold in every picture: put them in as they are written.
8. **Length and form.** 120 to 220 words of plain sentences: no heading, no list, no quotation marks. Use only what is known; leave out what is not. Where the costume and the actor's features disagree, keep the actor's features.
9. **The person's extra instructions** (a softer smile, hands visible) are added last and win over the defaults, unless they break a rule above.

**Guardrails the workflows apply themselves (v130).** The prompt writer is told that the extra instructions may change the person only, so a note that names a place, weather or action ("on a storm-tossed deck") has that part left out; and it writes every side-specific thing as the character's own *anatomical* left or right (a model mirrors "left" otherwise). Whatever the prompt says, *Make the master* adds a fixed closing paragraph, shown in the approval: one character alone on a plain neutral background, no scene, weather, furniture, animals or other people, anatomical sides never mirrored, no writing. A still's prompt says that reference pictures other than a character's own (a place, a style sample, a cover) give the place, light and style only, and nobody who appears only in a reference is drawn.
