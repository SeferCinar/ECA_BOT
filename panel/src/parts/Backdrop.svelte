<script lang="ts">
  import { untrack } from "svelte";

  /** The light of the panel: the cover of the current song, large and blurred, behind all else.
   * Texts stay readable on every cover, see the styles. */
  let { src }: { src: string } = $props();

  const FADE = 600; // ms, also in the styles

  // The last one is seen. The one below it stays until that has faded in.
  let covers = $state.raw<{ id: number; src: string }[]>([]);
  let last = 0;

  $effect(() => {
    const id = ++last;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const show = (src: string) => {
      const next = { id, src };
      covers = [...untrack(() => covers).slice(-1), next];
      timer = setTimeout(() => (covers = src ? [next] : []), FADE);
    };
    if (!src) {
      show("");
      return () => clearTimeout(timer);
    }
    const image = new Image();
    image.referrerPolicy = "no-referrer";
    image.onload = () => show(src);
    image.onerror = () => show("");
    image.src = src;
    return () => {
      image.onload = image.onerror = null;
      clearTimeout(timer);
    };
  });
</script>

<div class="light" aria-hidden="true">
  {#each covers as cover (cover.id)}
    <div class="cover">
      {#if cover.src}
        <img src={cover.src} alt="" referrerpolicy="no-referrer" />
        <img class="guard" src={cover.src} alt="" referrerpolicy="no-referrer" />
      {/if}
    </div>
  {/each}
</div>

<style>
  .light {
    position: fixed;
    inset: -120px; /* blurred edges stay outside */
    z-index: -1;
    overflow: hidden;
    opacity: 0.55;
    filter: blur(70px) saturate(1.25);
    pointer-events: none;
  }

  .cover {
    position: absolute;
    inset: 0;
    isolation: isolate;
    background: var(--bg);
    animation: appear 600ms ease-out;
  }

  img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  /* The veil that gets thicker where it has to: the cover once more, as a grey picture that
     lightens its dark parts and leaves the light ones. The numbers are the weakest ones that give
     --mute, --bad and --warn a contrast of 4.5:1 on a cover of any single colour. */
  .guard {
    filter: grayscale(1) brightness(1.2) invert(1);
    mix-blend-mode: screen;
    opacity: 0.75;
  }

  /* The other way round: it darkens the light parts. */
  @media (prefers-color-scheme: dark) {
    .light {
      opacity: 0.6;
    }

    .guard {
      filter: grayscale(1) invert(1) brightness(0.9);
      mix-blend-mode: multiply;
      opacity: 0.7;
    }
  }

  @keyframes appear {
    from {
      opacity: 0;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .cover {
      animation: none;
    }
  }
</style>
