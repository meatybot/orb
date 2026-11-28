<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts" module>
  // Imperative confirm: `if (await confirm({title, body, danger: true})) ...`
  interface Request { title: string; body: string; action?: string; danger?: boolean; typed?: string }

  let pending = $state<(Request & { resolve: (ok: boolean) => void }) | null>(null);

  export function confirm(req: Request): Promise<boolean> {
    const { promise, resolve } = Promise.withResolvers<boolean>();
    pending = { ...req, resolve };
    return promise;
  }
</script>

<script lang="ts">
  import Modal from "./Modal.svelte";

  let typedValue = $state("");
  let open = $state(false);

  $effect(() => {
    if (pending) {
      typedValue = "";
      open = true;
    }
  });

  function finish(ok: boolean) {
    pending?.resolve(ok);
    pending = null;
    open = false;
  }

  $effect(() => {
    if (!open && pending) finish(false);
  });
</script>

{#if pending}
  <Modal bind:open title={pending.title} danger={pending.danger} submitLabel={pending.action ?? "Confirm"}
    onsubmit={() => { if (!pending?.typed || typedValue === pending.typed) finish(true); }}>
    <p style="margin:0">{pending.body}</p>
    {#if pending.typed}
      <label class="field">Type <code>{pending.typed}</code> to confirm
        <input bind:value={typedValue} aria-label="Confirmation text" />
      </label>
    {/if}
  </Modal>
{/if}
