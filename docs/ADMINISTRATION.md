# Administration

Open **Administration** with the gear button in the top bar, or from the account menu. Its pages come in two groups: **Features** has **Transcription** and **Translation**, and **System** has **External providers**, **Workers** and **Storage**. The Anysub version is at the top right; include it in bug reports.

Container settings, such as the port, go in `.env` instead. See [Configuration](CONFIGURATION.md).

## Transcription

### Local models

Lists each Whisper model with its size, memory needs and how well it fits your hardware. The one marked **Recommended** is what Automatic picks.

**Download** fetches a model from Hugging Face. A failed download resumes when you try again. **Cancel** stops it and frees the space. The trash button deletes a model.

Downloading ahead isn't required, since models download on first use. It just means transcription starts right away and works offline.

The panel above the list shows the worker's hardware and free disk space. With several workers, pick one at the top: each has its own models.

### Transcription defaults

The starting values of the transcribe form. They can still be changed for each run.

- **Default model**: Automatic picks Large v3 Turbo on a GPU that fits it, and Small otherwise.
- **Spoken language**: set one if all your media is in the same language. Detection listens to the first 30 seconds.
- **Word timing**: whether word alignment is on by default.
- **Subtitle length**: the longest line in characters, with a preview.

## Translation

**Provider model** picks one of your external providers and one of its chat models. The list comes from the provider and shows only chat models; type the model's ID if the provider doesn't list them. Once saved, it's the first choice in the studio.

**Local model** is MADLAD-400 3B, a 2.8 GiB download that translates on your server. The studio offers it once it's downloaded. It downloads and deletes like the speech models.

## External providers

Adds speech services, such as OpenAI or Groq, whose models people can choose instead of the local ones. Each provider has a base URL and an optional API key. Adding one checks the connection and adds its transcription models. You can set a price per minute for each model, and the page counts its transcriptions and their estimated cost. Its chat models can translate; choose one under **Translation**. See [External providers](PROVIDERS.md).

## Workers

Lists each worker with its state (**Working**, **Ready** or **Offline**), hardware and downloaded models. A busy worker shows its current job. You can remove a worker you no longer use; it comes back if it connects again.

## Storage

**Upload limit** sets the largest file allowed, from 1 GiB to 10 TiB.

**Data disk** shows what uses the disk: media, previews, the database and free space.
