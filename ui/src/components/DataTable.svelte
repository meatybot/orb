<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts" generics="T">
  import type { Snippet } from "svelte";
  import type { Column } from "../lib/types";

  let { rows, columns, cell, actions, empty = "Nothing here yet.", filter = "", match, rowKey,
    selected = $bindable<string[]>([]), selectable = false, testid }: {
    rows: T[]; columns: Column<T>[]; cell: Snippet<[T, string]>; actions?: Snippet<[T]>; empty?: string;
    filter?: string; match?: (r: T) => string; rowKey: (r: T) => string; selected?: string[];
    selectable?: boolean; testid?: string;
  } = $props();

  let sortKey = $state<string | null>(null);
  let desc = $state(false);

  const view = $derived.by(() => {
    const q = filter.trim().toLowerCase();
    let out = q && match ? rows.filter((r) => match(r).toLowerCase().includes(q)) : rows;
    const col = columns.find((c) => c.key === sortKey);
    if (col?.sort) {
      const f = col.sort;
      out = [...out].sort((a, b) => {
        const x = f(a), y = f(b);
        const cmp = x < y ? -1 : x > y ? 1 : 0;
        return desc ? -cmp : cmp;
      });
    }
    return out;
  });

  function toggleSort(c: Column<T>) {
    if (!c.sort) return;
    if (sortKey === c.key) desc = !desc;
    else {
      sortKey = c.key;
      desc = false;
    }
  }

  function toggle(key: string) {
    selected = selected.includes(key) ? selected.filter((k) => k !== key) : [...selected, key];
  }
  const allSelected = $derived(view.length > 0 && view.every((r) => selected.includes(rowKey(r))));
</script>

<div class="table-wrap">
  <table class="data" data-testid={testid}>
    <thead>
      <tr>
        {#if selectable}
          <th style="width:32px"><input type="checkbox" aria-label="Select all" checked={allSelected}
            onchange={() => (selected = allSelected ? [] : view.map(rowKey))} /></th>
        {/if}
        {#each columns as c (c.key)}
          <th class:sortable={!!c.sort} class:num={c.num} style:width={c.width} onclick={() => toggleSort(c)}
            aria-sort={sortKey === c.key ? (desc ? "descending" : "ascending") : undefined}>
            {c.label}{#if sortKey === c.key}{desc ? " ↓" : " ↑"}{/if}
          </th>
        {/each}
        {#if actions}<th class="num"><span class="sr-only">Actions</span></th>{/if}
      </tr>
    </thead>
    <tbody>
      {#each view as r (rowKey(r))}
        <tr class:selected={selected.includes(rowKey(r))} data-row={rowKey(r)}>
          {#if selectable}
            <td><input type="checkbox" aria-label="Select {rowKey(r)}" checked={selected.includes(rowKey(r))}
              onchange={() => toggle(rowKey(r))} /></td>
          {/if}
          {#each columns as c (c.key)}
            <td class:num={c.num}>{@render cell(r, c.key)}</td>
          {/each}
          {#if actions}<td class="actions">{@render actions(r)}</td>{/if}
        </tr>
      {:else}
        <tr><td colspan={columns.length + (actions ? 1 : 0) + (selectable ? 1 : 0)} class="empty">{empty}</td></tr>
      {/each}
    </tbody>
  </table>
</div>
