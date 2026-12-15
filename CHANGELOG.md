# Changelog

Anysub follows [Semantic Versioning](https://semver.org). The web and worker images always share one version. Each release lists what changed for the people who run and use Anysub.

## [4.5.0-rc.1] - 2026-12-15

This release replaces the speech engine. whisper.cpp now transcribes instead of WhisperX, and the Qwen3 forced aligner from audio.cpp times the words, so the worker can use AMD, Intel and NVIDIA graphics cards, runs on ARM64, and comes in much smaller images. It also adds Parakeet v3, a second speech model that is several times faster on a CPU, for 25 European languages.

WhisperX runs on PyTorch, and PyTorch only uses NVIDIA cards. Anyone with an AMD or Intel GPU, including the graphics built into most laptops, transcribed on the CPU. PyTorch also made the worker image 3 GB, and about 9 GB with CUDA. On top of that, WhisperX 3.8.6 held the transformers library back at a version with six known security advisories, which I could only ignore until WhisperX moved on.

whisper.cpp and audio.cpp are C++ programs that need no Python machine learning libraries. The same code runs on the CPU, on any GPU with a Vulkan driver, and on NVIDIA cards through CUDA. The CPU worker image is now 1.1 GB and the NVIDIA one 1.9 GB.

Whisper on a CPU is slower than WhisperX was: a 7-minute Spanish clip with Large v3 Turbo took 176 seconds on a Ryzen 7 8845HS, against about 90 with WhisperX. Parakeet v3 transcribes the same clip in 97 seconds on that CPU with precise word timing, or 40 without. The laptop's built-in Radeon graphics, which WhisperX couldn't use, runs Large v3 Turbo in 54 seconds and Parakeet in 31. Word timing also covers fewer languages than before.

### Added

- AMD, Intel and other GPUs, built-in graphics included, transcribe through Vulkan with `compose.vulkan.yaml`. See [GPUs](docs/GPU.md).
- The worker finds a GPU it can reach and uses it on its own. `ANYSUB_DEVICE=cpu` keeps the models on the CPU.
- ARM64 images, for servers and boards such as the Raspberry Pi 5. The NVIDIA worker stays x86-64 only.
- Parakeet v3, NVIDIA's speech model, in the model picker next to Whisper. It knows 25 European languages: with it chosen, the language list shows only those, and a recording detected in another language stops with a message. It times every word itself, and in the aligner's languages the aligner refines those times unless you turn off word alignment. Where it writes far too little for the speech, as it can on unusual speech such as old legal Spanish, Whisper transcribes that passage again. A fluent slip into English can still get through, so Whisper stays the safer choice for such recordings. It can't take a prompt.
- `GET /api/v1/models` lists the `languages` a model knows, and a transcription in another language is refused.

### Changed

- whisper.cpp replaces WhisperX for local transcription, and a Qwen3 forced aligner times the words. The models keep their names, and a default model set to a WhisperX model moves to the same whisper.cpp model. Each model downloads again on first use, along with the aligner (1.1 GB), which all of them share.
- Word timing is more precise: on English test speech, 98% of words now land within 0.1 seconds of where they are spoken, against 93% with WhisperX. It works in English, Chinese, Cantonese, French, German, Italian, Japanese, Korean, Portuguese, Russian and Spanish. Other languages, such as Dutch, Polish and Turkish, which WhisperX could time, now get subtitles without word timings.
- The NVIDIA worker runs on the GTX 16 and RTX 20 series and newer, and no longer on the V100. Older cards can [build a worker of their own](docs/GPU.md#older-nvidia-cards).
- Transcriptions that were still waiting for WhisperX when you upgrade fail with a message to start again.

### Removed

- **Administration > Transcription > Precision**, and the batch size under **Advanced options**. whisper.cpp needs neither. The API refuses `batchSize`.
- The WhisperX models. The worker deletes them from the model volume when it first starts, and logs how much space that freed.

### Fixed

- The library and search results labeled transcripts with flag image names, such as "gb" for English. They now show language codes, such as EN.

### Security

- The web image runs Node.js 24.24.0, with the Node.js security releases up to December 2026.

## [4.4.0] - 2026-11-21

This release improves search, adds find and replace to the studio, and brings translation, using a provider's chat model or your own server.

### Added

- Search looks inside every transcript as well as project names, and lists each matching line with its time. Clicking a line opens the studio there. Put words in quotes for a phrase, or a minus before a word to leave it out. Filters narrow the list by language, status and date added, and the results can be sorted. Press `/` to jump to the search box.
- Find and replace in the studio, with `Ctrl/Command+F`. It can match case, whole words or a regular expression, and one undo reverses a **Replace all**.
- Translation. **Translate** in the studio title bar turns an original transcript into one or more languages, each a new transcript with the same timing. It uses a provider's chat model, or MADLAD-400 on your own server so nothing leaves it. Set it up under **Administration > Translation**.
- The New transcript form points out when the project already has a transcript from the same model, audio track and language.

### Changed

- The library's **Subtitle text** checkbox is gone: search always includes transcripts.
- Administration groups its pages into **Features** and **System**. The **Local models** page is gone: speech models are now listed and downloaded under **Transcription**, and MADLAD-400 under **Translation**.
- Update the web and worker images together. This web version refuses workers older than 4.4.

## [4.3.0] - 2026-11-17

This release lets you pick the audio track to transcribe in files with several, keeps several transcripts per project, and gives the studio its own player controls.

### Added

- A prompt under **Advanced options** when you transcribe: names and terms the model should spell the way you write them. It works with local models and with providers, and the API takes it as `prompt`.
- LRC export, for synced lyrics in music players.
- An **Audio track** choice when you transcribe a file with more than one, such as a film with a dub. Each transcript plays the track it came from, and the audio menu under the video can play another track while you edit. The API takes it as `audioTrack`.
- Several transcripts per project. **New transcript** replaces **Re-transcribe** and keeps the transcript you had, and a menu above the subtitle list switches between them. You can keep editing while a new one runs. The API lists each transcript's `audioTrack`.
- Playback speed, volume and full screen in the bar under the video, which replaces the browser's own player controls.
- **Media details**, from the studio's title bar, shows the file's tracks and the space each prepared audio track takes, and can rebuild or remove one.

### Changed

- The transcribe form keeps **Start transcription** at the bottom of the panel, and word alignment moved to **Advanced options**.
- Borders and dividers are easier to see in the dark theme.
- Transcripts from earlier **Re-transcribe** runs, which the studio used to hide, now show in the transcript menu, so you can open or delete them.
- Deleting a transcript or a project asks in a dialog that names it. The studio's menu no longer lists the individual waveform, thumbnail and preview files.
- The worker protocol is now 1.1. If you run a custom adapter image, rebuild it from the new worker image, because the application refuses workers on protocol 1.0. Adapters should transcribe the audio track a job asks for, as [Adapters](https://github.com/pluja/anysub/blob/main/docs/ADAPTERS.md) describes.

### Fixed

- In a file with several audio tracks, transcription could use a different track from the one the studio played.

## [4.2.0] - 2026-11-13

This release adds external providers, so Anysub can transcribe without a GPU, and a public API for scripts and other apps.

### Added

- External providers: transcribe with OpenAI, Groq or any service that offers OpenAI's transcription API. Add them under **Administration > External providers**, pick their models from the service's list, and set a price per minute to see what a run costs. Their models appear next to the local ones, and the form says where the audio goes. See [External providers](https://github.com/pluja/anysub/blob/main/docs/PROVIDERS.md).
- A public API under `/api/v1` for scripts and other apps: upload media, start and follow transcriptions, and download subtitles. Make personal tokens, read only or read and write, under **Account and API tokens**. Anysub serves an API reference page and an OpenAPI document. See [API](https://github.com/pluja/anysub/blob/main/docs/API.md).
- A remote-only worker image, `anysub-worker:<version>-remote`, for installations that only use providers. It is about 600 MB instead of 3 GB and needs no GPU. The install steps in the README show how to use it.
- Administrators get a settings button in the top bar that opens **Administration**.

### Changed

- Uploads are refused when they would leave less than 1 GB free on the data volume, so a large upload can't fill the disk and break the server.

## [4.1.0] - 2026-11-12

This release moves the web app to new versions of its main libraries. Nothing changes in how Anysub works.

### Changed

- The web image is smaller: 305 MB instead of 443 MB. It now ships only the code the server runs.
- The web app runs on SvelteKit 3 and better-auth 1.7.

### Security

- better-auth 1.7 fixes advisories in its device login, OAuth proxy and magic link features. Anysub doesn't use these features.

### Known issues

- The worker still uses PyTorch 2.8 and transformers 4.57, as in 4.0.3. The fixed versions need a newer WhisperX, which isn't released yet.

## [4.0.3] - 2026-11-12

This release updates more worker libraries with known security problems. Nothing changes in how Anysub works.

### Security

- Updated the worker libraries nltk, aiohttp, urllib3, multidict, lightning, Mako and OpenTelemetry to versions with security fixes. 4.0.2 missed these because its security check skipped the speech libraries.

### Known issues

- The worker still uses PyTorch 2.8 and transformers 4.57, which have published security advisories. The fixed versions need a newer WhisperX, which isn't released yet. The advisories are about loading untrusted model files and about features Anysub doesn't use. Anysub only downloads models from its own fixed list.

## [4.0.2] - 2026-11-11

This release updates Node.js and other dependencies with known security problems. Nothing changes in how Anysub works.

### Security

- The web image runs Node.js 24.22.2, with the Node.js security releases up to October 2026.
- Updated the web libraries SvelteKit, Zod and devalue to versions with security fixes.
- Updated the worker libraries Pillow, filelock, certifi and setuptools to versions with security fixes.

## [4.0.1] - 2026-11-11

Anysub 4.0.1 is the first published release of the Whishper rewrite. It replaces Whishper 3 completely, under a new name, and cannot read Whishper 3 data. [4.0.0](https://github.com/pluja/anysub/blob/main/CHANGELOG.md#400---2026-11-10) lists what Anysub does, and [Coming from Whishper 3](https://github.com/pluja/anysub/blob/main/docs/MIGRATING-FROM-WHISHPER.md) explains how to move over. This release fixes what a review found before 4.0.0 went out.

### Security

- The sign-in limit now holds when many attempts arrive at once.
- Asking for a password recovery code again prints the same code until it expires or is used, so nobody else can keep replacing it.
- A server error during sign-in is no longer reported as a wrong password.

### Fixed

- **Library and uploads**
  - An upload that stopped shows as **Upload paused** instead of keeping the library refreshing for a week.
  - The new project dialog checks the file type and size before sending anything, and explains a failed upload in plain words.
  - Leaving or reloading the page during an upload asks first, and a stopped upload no longer pulls you to its project later.
  - A finished upload cannot be sent twice, and the dialog no longer closes on a repeated `Escape` or a text selection dragged out of it.
  - Renaming a project keeps your place on the page, and reopening the rename no longer shows the previous error.
  - Library search ignores accents, so `cafe` finds "Café".
  - Cancelled projects are labelled **Cancelled**, and long names are shortened without breaking an emoji.
- **Studio**
  - No edit can move a cue past the end of the source anymore. Such a cue made every save fail; one that already exists is flagged **Ends after the source**.
  - Jumping to a cue that starts where the previous one ends selects that cue, so `I`, `O` and other edits change the right one.
  - `I`, `O` and split use the exact playhead during playback.
  - Moving a cue shifts its word timings with it, and changing its start or end clears them, so the JSON export never has words outside their cue.
  - On a narrow screen, following playback scrolls the cue list instead of the page.
  - Screen readers no longer read out the playback clock, progress and save state as they change.
  - Timeline ruler labels show fractions of a second when zoomed in.
  - A refused split shows as a notice instead of a save error, and holding `Shift+Delete` deletes one cue.
  - While media is prepared or transcribed, the studio checks progress with a small request instead of reloading the whole transcript every 1.5 seconds.
- **Models and workers**
  - Transcribing with a model that is not downloaded yet fetches it the same way the models page does, with a free-space check, progress and a working cancel.
  - A model download that fails resumes on retry instead of starting over, and a cancelled one frees its space.
  - Changing the language between runs no longer reloads the model, and an unsupported language fails with a clear message.
  - The models page shows a finished download or removal at once, and judges fit at the configured precision.
  - Removing a disconnected worker also cancels its running model tasks, and failure messages fit downloads and removals.
  - Media preparation interrupted by a crash or a short web restart completes on retry instead of failing or starting over.
  - Thumbnails of small videos are no longer upscaled.
  - The worker stops promptly when its container stops during a transcription, reports a job it cannot read instead of letting it expire, and checks its name and identity at startup.
- **Running Anysub**
  - An empty `DATA_ROOT` counts as unset.
  - Releasing a fix for an older version line never moves `latest` or the major image tag backwards.

## [4.0.0] - 2026-11-10

Anysub 4.0.0 is the first release of the Whishper rewrite. It replaces Whishper 3 completely, under a new name. It cannot read Whishper 3 data. [Coming from Whishper 3](https://github.com/pluja/anysub/blob/main/docs/MIGRATING-FROM-WHISHPER.md) explains what that means for you and how to move over.

### Added

- Transcription with WhisperX, from `tiny` to `large-v3-turbo`, in every language Whisper supports. Anysub picks a model that fits your hardware.
- Word-level timings from forced alignment.
- A subtitle studio: a waveform timeline, playback in sync, split, merge, retiming by drag or keyboard, undo and redo, and autosave with crash recovery.
- Warnings for cues that are too fast, too short, too long, or overlap.
- Export to SRT, WebVTT, plain text, and Anysub JSON with word timings.
- Resumable uploads, so hours-long recordings survive a dropped connection.
- A searchable project library.
- An administration area: download and remove models, set transcription defaults and precision, choose the upload limit, and watch disk space and workers.
- An owner account with a printed recovery code instead of email.
- Published images on the GitHub Container Registry: `ghcr.io/pluja/anysub` and `ghcr.io/pluja/anysub-worker`, with a `-cuda` worker for NVIDIA GPUs.

### Changed from Whishper 3

- Two containers instead of three. SQLite replaces MongoDB, and the LibreTranslate container is gone.
- No configuration before the first start. Anysub generates its secrets and stores them in its database.
- Images moved from Docker Hub (`pluja/whishper`) to the GitHub Container Registry.
- The default port is 5173 instead of 8082.

### Not in this release

- Translation. Whishper 3 used LibreTranslate for it.
- Transcribing from a URL.
- Importing an existing subtitle file.
- More than one account.
- ARM64 images.

[4.5.0-rc.1]: https://github.com/pluja/anysub/releases/tag/v4.5.0-rc.1
[4.4.0]: https://github.com/pluja/anysub/releases/tag/v4.4.0
[4.3.0]: https://github.com/pluja/anysub/releases/tag/v4.3.0
[4.2.0]: https://github.com/pluja/anysub/releases/tag/v4.2.0
[4.1.0]: https://github.com/pluja/anysub/releases/tag/v4.1.0
[4.0.3]: https://github.com/pluja/anysub/releases/tag/v4.0.3
[4.0.2]: https://github.com/pluja/anysub/releases/tag/v4.0.2
[4.0.1]: https://github.com/pluja/anysub/releases/tag/v4.0.1
[4.0.0]: https://github.com/pluja/anysub/releases/tag/v4.0.0
