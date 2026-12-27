<script lang="ts">
  interface Props {
    label: string;
    value: number;
    max: number;
    step?: number;
    disabled?: boolean;
    /** What a value means, for screen readers. */
    textOf: (value: number) => string;
    /** Called once, when the slider is let go. Until it is done the slider stays there. */
    onrelease: (value: number) => Promise<unknown>;
    /** While it is dragged, where it is; then null. */
    held?: number | null;
  }

  let {
    label,
    value,
    max,
    step = 1,
    disabled = false,
    textOf,
    onrelease,
    held = $bindable(null),
  }: Props = $props();

  const SETTLE = 300; // ms until the live state has what was just set

  let byKey = false; // held down, a key changes the value many times
  let isSent = true;
  let sent = 0;

  const shown = $derived(Math.min(held ?? value, max));

  function take(event: Event & { currentTarget: HTMLInputElement }) {
    held = event.currentTarget.valueAsNumber;
    isSent = false;
  }

  async function release() {
    byKey = false;
    if (isSent || held === null) return;
    isSent = true;
    const number = ++sent;
    await onrelease(held);
    setTimeout(() => {
      if (number === sent && isSent) held = null;
    }, SETTLE);
  }
</script>

<input
  type="range"
  min="0"
  {max}
  {step}
  {disabled}
  value={shown}
  aria-label={label}
  aria-valuetext={textOf(shown)}
  style:--filled="{max > 0 ? (shown / max) * 100 : 0}%"
  oninput={take}
  onchange={() => byKey || release()}
  onkeydown={() => (byKey = true)}
  onkeyup={release}
  onblur={release}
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
