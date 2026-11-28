<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import uPlot from "uplot";
  import "uplot/dist/uPlot.min.css";

  // Series colours come from the palette (--chart-1..6) in series order, so charts follow the theme.
  export interface Series { label: string; values: (number | null)[] }

  let { title, times, series, format = (v: number) => v.toFixed(1), height = 160, min = 0 }: {
    title: string; times: number[]; series: Series[]; format?: (v: number) => string; height?: number; min?: number;
  } = $props();

  let el: HTMLDivElement | undefined = $state();
  let plot: uPlot | null = null;
  let width = $state(400);
  let theme = $state(document.documentElement.dataset.theme);

  // uPlot bakes colours into the canvas; rebuild when the palette changes.
  $effect(() => {
    const mo = new MutationObserver(() => (theme = document.documentElement.dataset.theme));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  });

  function opts(w: number): uPlot.Options {
    const css = getComputedStyle(document.documentElement);
    const grid = css.getPropertyValue("--border").trim();
    const muted = css.getPropertyValue("--muted").trim();
    const axis = { stroke: muted, grid: { stroke: grid, width: 1 }, ticks: { stroke: grid, width: 1 } };
    return {
      width: w, height, legend: { show: true },
      cursor: { drag: { x: false, y: false } },
      scales: { x: { time: true }, y: { range: (_u, _lo, hi) => [min, Math.max(hi * 1.15, min + 1e-9)] } },
      axes: [axis, { ...axis, size: 64, values: (_u, vals) => vals.map((v) => format(v)) }],
      series: [{}, ...series.map((s, i) => {
        const color = css.getPropertyValue(`--chart-${(i % 6) + 1}`).trim();
        return { label: s.label, stroke: color, width: 1.5, fill: `${color}22`,
          value: (_u: uPlot, v: number | null) => (v == null ? "–" : format(v)) };
      })],
    };
  }

  $effect(() => {
    void theme;
    if (!el) return;
    plot?.destroy();
    plot = new uPlot(opts(width), [times, ...series.map(() => [])], el);
  });

  $effect(() => {
    if (plot) plot.setData([times, ...series.map((s) => s.values)]);
  });

  $effect(() => {
    if (plot && width) plot.setSize({ width, height });
  });

  $effect(() => () => plot?.destroy());
</script>

<div class="card">
  <header><h3>{title}</h3></header>
  <div class="body" bind:clientWidth={width}>
    <div class="chart" bind:this={el} role="img" aria-label="{title} chart"></div>
  </div>
</div>
