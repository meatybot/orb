<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import type { Snippet } from "svelte";

  let { open = $bindable(false), title, wide = false, busy = false, submitLabel = "Save", danger = false,
    onsubmit, children, footer }: {
    open?: boolean; title: string; wide?: boolean; busy?: boolean; submitLabel?: string; danger?: boolean;
    onsubmit?: () => void | Promise<void>; children: Snippet; footer?: Snippet;
  } = $props();

  let dlg: HTMLDialogElement | undefined = $state();

  $effect(() => {
    if (!dlg) return;
    if (open && !dlg.open) dlg.showModal();
    if (!open && dlg.open) dlg.close();
  });

  async function submit(e: SubmitEvent) {
    e.preventDefault();
    await onsubmit?.();
  }
</script>

<dialog bind:this={dlg} class="modal" class:wide onclose={() => (open = false)} aria-label={title}>
  {#if open}
    <form onsubmit={submit}>
      <header>
        <h2 class="grow">{title}</h2>
        <button type="button" class="btn ghost icon" aria-label="Close" onclick={() => (open = false)}>✕</button>
      </header>
      <div class="content">{@render children()}</div>
      <footer>
        {#if footer}{@render footer()}{:else}
          <button type="button" class="btn" onclick={() => (open = false)}>Cancel</button>
          {#if onsubmit}
            <button type="submit" class="btn {danger ? 'danger solid' : 'primary'}" disabled={busy}>
              {#if busy}<span class="spinner"></span>{/if}{submitLabel}
            </button>
          {/if}
        {/if}
      </footer>
    </form>
  {/if}
</dialog>
