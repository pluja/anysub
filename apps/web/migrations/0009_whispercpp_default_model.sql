-- whisper.cpp replaced WhisperX and offers the same Whisper models under the
-- same IDs, so a default model keeps pointing at the model it named.
UPDATE `instance_settings`
SET `default_model` = 'whispercpp:' || substr(`default_model`, length('whisperx:') + 1)
WHERE `default_model` LIKE 'whisperx:%';
