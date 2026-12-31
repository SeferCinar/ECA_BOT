<script lang="ts">
  import type { Snippet } from "svelte";
  import { indexAt, mostOf, stepOf } from "../lib/charts";

  interface Props {
    /** What it shows. */
    label: string;
    /** All values, row by row. */
    counts: number[];
    columns?: number;
    /** A value in words, with its name. */
    textOf: (index: number) => string;
    /** The drawing, with the value that is chosen. */
    children: Snippet<[number | null]>;
  }

  /** The values of a drawing are read above it: of the place where the pointer is, a finger has
   * touched or the arrow keys lead to. */
  let { label, counts, columns = counts.length, textOf, children }: Props = $props();

  let chosen = $state<number | null>(null);
  const most = $derived(mostOf(counts));
  const at = $derived(chosen !== null && chosen < counts.length ? chosen : null);

  function point(event: PointerEvent & { currentTarget: HTMLElement }) {
    const box = event.currentTarget.getBoundingClientRect();
    const column = indexAt(event.clientX - box.left, box.width, columns);
    const row = indexAt(event.clientY - box.top, box.height, counts.length / columns);
    chosen = row * columns + column;
  }

  function press(event: KeyboardEvent) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const next = stepOf(event.key, at ?? most, counts.length, columns);
    if (next === null) return;
    event.preventDefault(); // the page stays where it is
    chosen = next;
  }
</script>

<p class="mute digits" aria-hidden="true">{at === null ? `En çok ${textOf(most)}` : textOf(at)}</p>
<!-- For screen readers it is a slider that goes through the values. -->
<div
  role="slider"
  tabindex="0"
  aria-label={label}
  aria-valuemin={1}
  aria-valuemax={counts.length}
  aria-valuenow={(at ?? most) + 1}
  aria-valuetext={textOf(at ?? most)}
  onpointerdown={point}
  onpointermove={point}
  onpointerleave={(event) => event.pointerType === "mouse" && (chosen = null)}
  onkeydown={press}
  onblur={() => (chosen = null)}
>
  {@render children(at)}
</div>

<style>
  p {
    margin-bottom: 8px;
    font-size: var(--small);
  }

  div {
    touch-action: pan-y;
    user-select: none;
  }

  div:focus-visible {
    outline-offset: 4px;
  }
</style>
