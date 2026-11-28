// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

// Theme selection: "system" follows prefers-color-scheme live; the resolved value goes on
// <html data-theme>, which app.css keys the dark palette on.
import type { ITheme } from "@xterm/xterm";

export type ThemeChoice = "system" | "light" | "dark";

const KEY = "orb.theme";
const media = matchMedia("(prefers-color-scheme: dark)");

export function themeChoice(): ThemeChoice {
  const v = localStorage.getItem(KEY);
  return v === "light" || v === "dark" ? v : "system";
}

function resolve(choice: ThemeChoice): "light" | "dark" {
  return choice === "system" ? (media.matches ? "dark" : "light") : choice;
}

export function applyTheme(choice: ThemeChoice = themeChoice()) {
  localStorage.setItem(KEY, choice);
  document.documentElement.dataset.theme = resolve(choice);
}

media.addEventListener("change", () => {
  if (themeChoice() === "system") applyTheme("system");
});


// Flexoki's official dark terminal palette (github.com/kepano/flexoki, kitty/flexoki_dark.conf).
// The console stays dark in both UI modes.
export const terminalTheme: ITheme = {
  background: "#100F0F", foreground: "#CECDC3", cursor: "#CECDC3", cursorAccent: "#100F0F",
  selectionBackground: "#403E3C",
  black: "#100F0F", red: "#AF3029", green: "#66800B", yellow: "#AD8301",
  blue: "#205EA6", magenta: "#A02F6F", cyan: "#24837B", white: "#878580",
  brightBlack: "#6F6E69", brightRed: "#D14D41", brightGreen: "#879A39", brightYellow: "#D0A215",
  brightBlue: "#4385BE", brightMagenta: "#CE5D97", brightCyan: "#3AA99F", brightWhite: "#CECDC3",
};
