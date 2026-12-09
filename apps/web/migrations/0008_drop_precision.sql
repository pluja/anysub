PRAGMA foreign_keys=OFF;--> statement-breakpoint
CREATE TABLE `__new_instance_settings` (
	`id` integer PRIMARY KEY DEFAULT 1 NOT NULL,
	`default_model` text,
	`default_language` text,
	`word_alignment` integer DEFAULT true NOT NULL,
	`max_line_length` integer DEFAULT 42 NOT NULL,
	`max_upload_bytes` integer DEFAULT 536870912000 NOT NULL,
	`translation_provider_id` text,
	`translation_model` text,
	`updated_at` integer DEFAULT (cast(unixepoch('subsec') * 1000 as integer)) NOT NULL,
	CONSTRAINT "instance_settings_singleton_check" CHECK("__new_instance_settings"."id" = 1),
	CONSTRAINT "instance_settings_line_length_check" CHECK("__new_instance_settings"."max_line_length" between 20 and 120),
	CONSTRAINT "instance_settings_upload_limit_check" CHECK("__new_instance_settings"."max_upload_bytes" > 0)
);
--> statement-breakpoint
INSERT INTO `__new_instance_settings`("id", "default_model", "default_language", "word_alignment", "max_line_length", "max_upload_bytes", "translation_provider_id", "translation_model", "updated_at") SELECT "id", "default_model", "default_language", "word_alignment", "max_line_length", "max_upload_bytes", "translation_provider_id", "translation_model", "updated_at" FROM `instance_settings`;--> statement-breakpoint
DROP TABLE `instance_settings`;--> statement-breakpoint
ALTER TABLE `__new_instance_settings` RENAME TO `instance_settings`;--> statement-breakpoint
PRAGMA foreign_keys=ON;