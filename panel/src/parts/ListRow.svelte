<script lang="ts">
  import Icon from "./Icon.svelte";

  interface Props {
    name: string;
    /** How long it is, or what kind of list. */
    about: string;
    href: string;
    /** Then there is nothing to play. */
    isEmpty?: boolean;
    onplay: () => Promise<unknown>;
  }

  /** A list: a click opens it, the button plays it. For the inside of an <li>. */
  let { name, about, href, isEmpty = false, onplay }: Props = $props();

  let isBusy = $state(false);

  async function play(event: MouseEvent) {
    if (isBusy || event.detail > 1) return; // a double click means it once
    isBusy = true;
    await onplay();
    isBusy = false;
  }
</script>

<a {href} title={name}>
  <b class="line" dir="auto">{name}</b>
  <span class="mute digits">{about}</span>
</a>
<button
  class="icon"
  aria-label="{name}: çal"
  title="Çal"
  disabled={isBusy || isEmpty}
  onclick={play}
>
  <Icon name="play" />
</button>

<style>
  a {
    display: flex;
    flex: 1;
    gap: var(--gap);
    align-items: center;
    min-width: 0;
    height: 100%;
    padding: 0 8px;
    border-radius: 10px;
    text-decoration: none;
  }

  b {
    flex: 1;
    font-weight: 600;
  }

  .digits {
    flex: none;
  }

  @media (hover: hover) {
    a:hover {
      background: var(--veil);
    }
  }
</style>
