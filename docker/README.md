# The Screenplay Studio worker

One image, `screenplay-studio-worker`, holds every kind of job the Screenplay Studio package hands to a worker. It is tagged with the package version it goes with (`v33` for package v33), so you can always tell which image a package needs.

| Job kind | What it does |
|---|---|
| `audio-cut`, `filmstrip`, `render` | the rough-cut audio, the filmstrip page to approve, and the final video (kept on the story as `video`) |
| `script` | the screenplay: Fountain, PDF (Courier 12), HTML and a breakdown |
| `import-beats` | a story's Fountain into chapters, beats, lines, characters, scenes and sounds |
| `import-voices` | the ElevenLabs voices into voice records |
| `capture-list` | a story's screenshots, clips, console outputs and text slides as a table in its Capture list, and what is still missing; a screenshot or clip called `<story>-<name>` (else `<name>`) is put into its beat, and a text file of that name into the beat's Console outputs (v246) once it passes the check for secret-shaped text (`secret_check.py`: private keys, bearer and Authorization values, JWTs, 32-character hex or base64 runs, `password=`/`token=`/`secret=`/`api_key=` values, cloud access keys, the story's Mask words), which refuses it by file and line without showing the value. The same kind as before, with new behaviour: the image is rebuilt for v246 |
| `cut-in-screens` | a story's screenshot and clip beats that say their seconds moved over to cut-ins (Cut in ticked: the picture is laid over the narration for those seconds), or back with `undo`; light, it only reads the beats and ticks a box (v245) |
| `convert-audio` | a recording a browser made (webm, ogg) into an mp3 or m4a, and the entry's field pointed at it |
| `measure-audio` | the real length of the recording in an entry's audio field (a browser's webm has none in its header: it is decoded), written to the entry's `duration_seconds`; the file is not changed. A length the field refuses (a limit in the content model) is not written: the job still ends done, with the length in its result and Marvin's reason in its log |
| `describe-audio` | what a take's recording says about itself: its make, loudness (LUFS), average level, loudest moment, noise floor, clipping, the silence before and after, and where it came from (when the take does not say); the file is not changed |
| `describe-video` | a beat's clip (the video in its `clip` field): its length, its picture's size as a player shows it, its frame rate, whether it has sound and a poster frame, written to the beat (`clip_seconds`, `clip_width`, `clip_height`, `clip_has_audio`, `clip_poster`) and to the video's own metadata (`video`); a clip with sound is queued for `transcribe-clip`. Given `asset` (slug or id) and no entry, a recording on its own: its facts go to its metadata only, `video` for a file with a picture, `audio` (`duration_seconds`, `codec`, `sample_rate`, `channels`, `format`) for a sound, with no poster and no transcription; the file is not changed |
| `transcribe` | a recording into text (faster-whisper, free, on the CPU); the result names the recording by its asset id (`source_id`) and name (`source_name`) |
| `transcribe-clip` | what is said in a beat's clip, written to the beat as `clip_text` and `clip_words` (each word's start and end from the start of the recording); runs on the transcriber |
| `report-heard` | what the Media package heard in a take, written onto the take: the words (`heard`), the language, the pace (`words_per_minute`) and how much of the line's written text it says, in order (`match`, percent). Nothing is listened to: the words are the take's Recording's, which Media's `media-transcribe` wrote. Light, so it runs on the runner; a worker started before v244 does not offer it until its `WORKER_KINDS` names it and the image is v244 |

The workers only reach **out** to Marvin and poll for `job` records; nothing listens. Run one container for the light jobs and one for transcribing (a long transcription then never holds up a filmstrip); `WORKER_KINDS` chooses what each offers.

```
docker/build.sh                                  # builds marvin-worker-base (../MarvinWorker), marvin-media-worker:m<N> (../MarvinMedia), then screenplay-studio-worker:v<package version>
STUDIO_SKIP_MEDIA=1 docker/build.sh              # or on the marvin-media-worker:m<N> already built (MEDIA_VERSION=m<N> picks another)
mkdir -p ~/.config/screenplay-studio
cp docker/worker.env.example ~/.config/screenplay-studio/worker.env   # fill in MARVIN_USER_TOKEN; keep it out of the repository (chmod 600)
docker volume create transcribe-models
export STUDIO_ENV_FILE=~/.config/screenplay-studio/worker.env STUDIO_VERSION=v33 STUDIO_UID=$(id -u) STUDIO_GID=$(id -g)
docker compose -f docker/compose.yml up -d
docker logs -f desktop-runner                    # or desktop-transcriber
docker exec -it desktop-runner bash              # a shell inside it
```

**One token each, and names that say whose they are.** The two containers can share one token (above), but a token for each is easier to live with: each is pinned to the workspace, acts as an Editor at most (Settings, Workers, "Add a worker" makes one), and can be revoked alone. Name the containers for the workspace and what they do; the name is also the worker's name in Marvin, so keep it the same from one start to the next, or the worker shows up twice:

```
export STUDIO_RUNNER_NAME=lowburnstudio-studio        STUDIO_RUNNER_ENV_FILE=~/.config/marvin-workers/lowburnstudio-studio.env
export STUDIO_TRANSCRIBER_NAME=lowburnstudio-transcriber  STUDIO_TRANSCRIBER_ENV_FILE=~/.config/marvin-workers/lowburnstudio-transcriber.env
docker compose -f docker/compose.yml up -d     # each env file: MARVIN_API_URL and MARVIN_USER_TOKEN, mode 600
```

Unset, the names are `desktop-runner` and `desktop-transcriber` and both read `STUDIO_ENV_FILE`, as before. The `import-voices` job (the ElevenLabs voice list): since package v249 its workflow asks the integration for the list inside Marvin (with your own rights) and hands it to the job, so a token capped at Editor can run it. A job queued without a list (an older workflow, or by hand) calls the Admin-only integrations API itself and gets a 403 on an Editor-capped token.

- **Renders stay inside Marvin.** The video is an asset on the story; no copy is written to a folder on this machine. Marvin gets a smaller 720x1280 copy by default, because its upload limit is 100 MB; `quality: full` uploads the 1080x1920 file when it fits.
- **Keep a full-quality copy in a folder (opt-in).** The `render` job also copies the full-quality file to the folder `STUDIO_OUT_DIR` names, when that variable is set (not for drafts). The image's default is `/out`, so the compose file sets it to an empty value for the runner, which turns the copy off. To turn it on, make the folder, set `STUDIO_OUT_DIR: /out` in the runner's `environment` and uncomment the `volumes` example under it (the runner runs as your user, `STUDIO_UID`/`STUDIO_GID`, so it can write there):

  ```
  mkdir -p ~/screenplay-studio-out
  ```
  ```yaml
      environment:
        STUDIO_OUT_DIR: /out
      volumes:
        - ${STUDIO_OUT:-${HOME}/screenplay-studio-out}:/out
  ```
  A copy that cannot be written (a folder the worker's user may not write to) is noted on the job and never fails the video. The `endpoint` service still mounts `/out`.
- **The transcription model** is downloaded the first time and kept in the `transcribe-models` volume (`/models`, the same folder in every worker image: the Media worker and the local voice worker use this volume too). While it downloads, the Workers page says `busy: downloading model`, so a first transcription is not mistaken for a worker that has gone offline.
- **No Node in the image.** The base image has none, and no Marvin CLI: a job talks to Marvin with `marvin_api` (`import-voices` too).
- **After changing the code**, rebuild with `docker/build.sh` and `docker compose up -d --force-recreate`. A running container keeps the code it was built with.
- Needs a Marvin workspace with the package installed and a token pinned to that workspace.
- **The image chain** (Media package design §6): `marvin-worker-base` → `marvin-media-worker:m<N>` (InnerOpen/marvin-media: ffmpeg,
  faster-whisper, and the `mediajobs` helpers the render imports) → `screenplay-studio-worker:v<N>`. Build them in that order (`docker/build.sh`
  does). The image also holds the Media package's kinds (`media-describe`, `media-transcribe`, `media-link`, `media-backfill`), but the compose
  file does not offer them: the Media worker (`<workspace>-media`, from InnerOpen/marvin-media's compose) does, so Media's version moves on
  its own and a backfill never queues ahead of a render. Two containers offering one kind would both poll for it. To move them here instead,
  stop the Media container first, then add `media-describe,media-link` to the runner's `WORKER_KINDS` and `media-transcribe,media-backfill` to
  the transcriber's (a backfill can transcribe inside its own job).

## Which image is running

A container cannot see its own image name, so the image bakes it in (`WORKER_IMAGE`, `WORKER_VERSION`, `WORKER_REVISION`) and each worker's heartbeat reports it. Marvin's **Settings -> Workers** page shows it beside each worker (needs a Marvin that shows the fields); the worker records hold `image`, `version` and `revision` either way. A revision ending `-dirty` means the image was built from uncommitted changes. From the shell: `docker inspect desktop-runner --format '{{.Config.Image}}'`.

## Taking jobs by POST (optional, off by default)

The two workers poll Marvin and listen on nothing. The image can also be a standing worker that is *sent* jobs:

```
# put a long random WORKER_TOKEN in your env file, then:
docker compose -f docker/compose.yml --profile endpoint up -d endpoint
curl http://127.0.0.1:8080/health
curl -X POST http://127.0.0.1:8080/jobs -H "Authorization: Bearer $WORKER_TOKEN" \
     -d '{"kind": "import-beats", "job": "<an existing job record slug>", "args": {"story": "my-story", "dry_run": "yes"}}'     # 202 at once
```

It answers `202` and runs the job, writing the status, log and result onto the `job` record you name (it must already exist, and its status must not be `queued`, or a polling worker may take it first). It is bound to `127.0.0.1` only; Marvin's `request` step reaches public hosts only, so something must put a public address in front of it (a reverse proxy or tunnel) before a workflow can call it. Any of the eight job kinds can be sent.

