-- No worker offers WhisperX any more, so a job queued for it would wait forever
-- and keep its project marked as being transcribed.
UPDATE `jobs`
SET `state` = 'failed',
  `error` = json_object(
    'code', 'adapter_unavailable',
    'message', 'Anysub no longer includes WhisperX. Start again with a whisper.cpp model.',
    'retryable', json('false')
  ),
  `progress_message` = 'Anysub no longer includes WhisperX. Start again with a whisper.cpp model.',
  `leased_by` = NULL,
  `lease_token_hash` = NULL,
  `lease_expires_at` = NULL
WHERE `state` IN ('queued', 'leased')
  AND json_extract(`payload`, '$.adapterId') = 'whisperx';
--> statement-breakpoint
UPDATE `transcription_runs`
SET `status` = 'failed'
WHERE `adapter_id` = 'whisperx' AND `status` IN ('queued', 'running');
