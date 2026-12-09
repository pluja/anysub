<script lang="ts">
  import Flag from "#lib/components/Flag.svelte";
  import Icon from "#lib/components/Icon.svelte";
  import Picker from "#lib/components/ui/Picker.svelte";
  import {
    DETECT_LANGUAGE,
    LANGUAGES,
    matchesLanguage,
    type Language,
  } from "#lib/shared/languages.ts";

  const DETECT_AUTOMATICALLY: Language = {
    code: DETECT_LANGUAGE,
    name: "Detect automatically",
    nativeName: "",
    flag: null,
    common: true,
  };
  type Props = {
    initial?: string;
    label?: string;
    value?: string;
    // The languages to offer, or null for all of them.
    languages?: string[] | null;
  };

  // Without a binding, the value starts at `initial` once: a later change to
  // the default must not discard a choice.
  let {
    initial = DETECT_LANGUAGE,
    label = "Spoken language",
    value = $bindable(initial),
    languages = null,
  }: Props = $props();

  // The current choice stays listed, so the field never turns blank when the
  // offered languages shrink. The form says why it no longer fits.
  const options = $derived([
    DETECT_AUTOMATICALLY,
    ...LANGUAGES.filter(
      (language) =>
        languages === null ||
        languages.includes(language.code) ||
        language.code === value,
    ),
  ]);

  function matchesSearchedLanguage(language: Language, query: string): boolean {
    return (
      language !== DETECT_AUTOMATICALLY && matchesLanguage(language, query)
    );
  }

  function groupOf(language: Language): string {
    if (language.code === DETECT_LANGUAGE) return "";
    return language.common ? "Common" : "Other languages";
  }
</script>

{#snippet languageLabel(language: Language)}
  <span class="flex min-w-0 items-center gap-2.5">
    {#if language.code === DETECT_LANGUAGE}
      <span class="grid h-4.5 w-6 shrink-0 place-items-center text-text-muted">
        <Icon name="globe" size={18} />
      </span>
    {:else}
      <Flag flag={language.flag} placeholder={language.code} />
    {/if}
    <span class="min-w-0 truncate text-sm text-text">{language.name}</span>
    {#if language.nativeName && language.nativeName !== language.name}
      <span class="min-w-0 truncate text-xs text-text-muted" dir="auto">
        {language.nativeName}
      </span>
    {/if}
  </span>
{/snippet}

<Picker
  {label}
  name="language"
  {options}
  key={(language) => language.code}
  bind:value
  title="Choose the spoken language"
  searchLabel="Search languages"
  matches={matchesSearchedLanguage}
  group={groupOf}
>
  {#snippet selection(language)}
    {#if language}{@render languageLabel(language)}{/if}
  {/snippet}
  {#snippet option(language)}
    {@render languageLabel(language)}
  {/snippet}
</Picker>
