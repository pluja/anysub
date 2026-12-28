<script lang="ts">
  import { onDestroy } from "svelte";
  import Icon from "#lib/components/Icon.svelte";
  import Button from "#lib/components/ui/Button.svelte";
  import {
    formatRecordingTime,
    preferredRecordingType,
    recordingFilename,
  } from "./recording";

  type Props = {
    disabled?: boolean;
    onRecorded: (file: File) => void;
  };

  let { disabled = false, onRecorded }: Props = $props();

  let status = $state<"idle" | "starting" | "recording">("idle");
  let error = $state<string | null>(null);
  let elapsedSeconds = $state(0);

  let recorder: MediaRecorder | null = null;
  let stream: MediaStream | null = null;
  let chunks: Blob[] = [];
  let timer: ReturnType<typeof setInterval> | null = null;
  let discardOnStop = false;

  const supported =
    typeof navigator !== "undefined" &&
    typeof MediaRecorder !== "undefined" &&
    navigator.mediaDevices?.getUserMedia !== undefined;

  onDestroy(() => stopRecording(true));

  async function startRecording() {
    error = null;
    status = "starting";
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      status = "idle";
      error =
        "Microphone access was blocked. Allow it in your browser, then try again.";
      return;
    }

    const type = preferredRecordingType((mimeType) =>
      MediaRecorder.isTypeSupported(mimeType),
    );
    chunks = [];
    discardOnStop = false;
    recorder = new MediaRecorder(
      stream,
      type ? { mimeType: type.mimeType } : undefined,
    );
    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    recorder.onstop = () => finishRecording(type?.extension ?? "webm");
    recorder.start();
    elapsedSeconds = 0;
    status = "recording";
    timer = setInterval(() => (elapsedSeconds += 1), 1000);
  }

  function stopRecording(discard = false) {
    discardOnStop = discard;
    if (timer) clearInterval(timer);
    timer = null;
    if (recorder && recorder.state !== "inactive") {
      recorder.stop();
    } else {
      releaseStream();
      status = "idle";
    }
  }

  function finishRecording(extension: string) {
    const mimeType = recorder?.mimeType;
    releaseStream();
    status = "idle";
    if (discardOnStop || chunks.length === 0) return;
    const blob = new Blob(chunks, { type: mimeType });
    if (blob.size === 0) return;
    onRecorded(
      new File([blob], recordingFilename(extension, new Date()), {
        type: blob.type,
      }),
    );
  }

  function releaseStream() {
    stream?.getTracks().forEach((track) => track.stop());
    stream = null;
    recorder = null;
  }
</script>

{#if supported}
  <div class="grid gap-1.5">
    <div class="flex items-center gap-3">
      {#if status === "recording"}
        <span
          class="size-2.5 shrink-0 animate-pulse rounded-full bg-danger motion-reduce:animate-none"
          aria-hidden="true"
        ></span>
        <span class="text-sm text-text">
          Recording
          <span class="font-mono tabular-nums">
            {formatRecordingTime(elapsedSeconds)}
          </span>
        </span>
        <Button size="sm" onclick={() => stopRecording()}>
          <Icon name="pause" size={14} />
          Stop
        </Button>
        <Button size="sm" onclick={() => stopRecording(true)}>
          Discard
        </Button>
      {:else}
        <Button
          size="sm"
          {disabled}
          loading={status === "starting"}
          onclick={() => void startRecording()}
        >
          <Icon name="microphone" size={14} />
          Record with microphone
        </Button>
        <span class="text-xs text-text-muted">
          Speak now, transcribe the recording as a new project.
        </span>
      {/if}
    </div>
    {#if error}
      <p class="text-xs text-danger" role="alert">{error}</p>
    {/if}
  </div>
{/if}
