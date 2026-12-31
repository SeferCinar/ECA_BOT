<script lang="ts">
  import { Hold } from "../lib/hold.svelte";
  import { Steady } from "../lib/steady";

  interface Props {
    id?: string;
    label: string;
    value: number;
    max: number;
    step?: number;
    disabled?: boolean;
    /** What a value means, for screen readers. */
    textOf: (value: number) => string;
    /** What the value is about, for example the id of the song. If that is another one when the
     * slider is let go, nothing is sent. */
    of?: unknown;
    /** The value goes on by itself. */
    isRunning?: boolean;
    /** Called once, when the slider is let go. Until it is done the slider stays there. */
    onrelease: (value: number) => Promise<unknown>;
    /** Only to read: where it is while it is dragged, else null. */
    held?: number | null;
  }

  let {
    id,
    label,
    value,
    max,
    step = 1,
    disabled = false,
    textOf,
    of,
    isRunning = false,
    onrelease,
    held = $bindable(null),
  }: Props = $props();

  let input: HTMLInputElement | null = null;
  let byKey = false; // held down, a key changes the value many times

  const hold = new Hold({
    of: () => of,
    isHere: () => input?.isConnected ?? false,
    send: (value) => onrelease(value),
  });
  const shown = $derived(Math.min(hold.value ?? value, max));
  $effect.pre(() => {
    held = hold.value;
  });

  let isFocused = $state(false);
  $effect(() => {
    if (disabled) isFocused = false; // there is no "blur" then
  });
  const steady = new Steady();
  const told = $derived(
    isRunning
      ? steady.next(shown, { of, isHeld: hold.value !== null, hasFocus: isFocused })
      : shown,
  );

  function release() {
    byKey = false;
    void hold.release();
  }
</script>

<!-- "change" does not come if it is let go where it was taken. -->
<input
  bind:this={input}
  {id}
  type="range"
  min="0"
  {max}
  {step}
  {disabled}
  value={shown}
  aria-label={label}
  aria-valuetext={textOf(told)}
  style:--filled="{max > 0 ? (shown / max) * 100 : 0}%"
  oninput={(event) => hold.take(event.currentTarget.valueAsNumber)}
  onchange={() => byKey || release()}
  onkeydown={() => (byKey = true)}
  onkeyup={release}
  onpointerup={release}
  onpointercancel={release}
  onfocus={() => (isFocused = true)}
  onblur={() => {
    isFocused = false;
    release();
  }}
/>

<style>
  input {
    display: block;
    width: 100%;
    min-width: 0;
    height: var(--touch);
    margin: 0;
    background: none;
    appearance: none;
    cursor: pointer;
    touch-action: pan-y;
    --line: linear-gradient(to right, var(--ink) var(--filled), var(--track) var(--filled));
  }

  input:disabled {
    cursor: default;
  }

  input::-webkit-slider-runnable-track {
    height: 6px;
    border-radius: 3px;
    background: var(--line);
  }

  input::-moz-range-track {
    height: 6px;
    border-radius: 3px;
    background: var(--line);
  }

  input::-webkit-slider-thumb {
    width: 14px;
    height: 14px;
    margin-top: -4px;
    border: 0;
    border-radius: 50%;
    background: var(--ink);
    appearance: none;
  }

  input::-moz-range-thumb {
    width: 14px;
    height: 14px;
    border: 0;
    border-radius: 50%;
    background: var(--ink);
  }

  /* Without a place to go to there is nothing to take hold of. */
  input:disabled::-webkit-slider-thumb {
    visibility: hidden;
  }

  input:disabled::-moz-range-thumb {
    visibility: hidden;
  }
</style>
