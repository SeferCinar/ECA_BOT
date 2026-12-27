<script lang="ts" module>
  // All icons: one colour, filled, on 24 × 24.
  const PATHS = {
    play: "M7 4v16l13-8z",
    pause: "M6 4h4v16H6zM14 4h4v16h-4z",
    previous: "M6 5h2v14H6zM20 5v14L9 12z",
    next: "M16 5h2v14h-2zM4 5v14l11-7z",
    stop: "M5 5h14v14H5z",
    loop: "M17 2l4 4-4 4V7H7v4H5V5h12zM7 22l-4-4 4-4v3h10v-4h2v6H7z",
    loopOne: "M17 2l4 4-4 4V7H7v4H5V5h12zM7 22l-4-4 4-4v3h10v-4h2v6H7zM11 9h2v6h-1.6v-4H10V9.6z",
    radio:
      "M12 10a2 2 0 110 4 2 2 0 010-4zM7 7l1.4 1.4a5 5 0 000 7.2L7 17a7 7 0 010-10zm10 0a7 7 0 010 10l-1.4-1.4a5 5 0 000-7.2z",
    volume: "M4 9v6h4l5 5V4L8 9zM16 8a5 5 0 010 8z",
    search:
      "M10 3a7 7 0 015.5 11.3l5 5-1.4 1.4-5-5A7 7 0 1110 3zm0 2a5 5 0 100 10 5 5 0 000-10z",
    grip: "M8 5h3v3H8zM13 5h3v3h-3zM8 11h3v3H8zM13 11h3v3h-3zM8 17h3v3H8zM13 17h3v3h-3z",
    more: "M12 4a2 2 0 110 4 2 2 0 010-4zm0 6a2 2 0 110 4 2 2 0 010-4zm0 6a2 2 0 110 4 2 2 0 010-4z",
    close: "M6.4 5L12 10.6 17.6 5 19 6.4 13.4 12l5.6 5.6-1.4 1.4-5.6-5.6L6.4 19 5 17.6l5.6-5.6L5 6.4z",
    add: "M11 5h2v6h6v2h-6v6h-2v-6H5v-2h6z",
    note: "M10 4l9-2v13.5a3 3 0 11-2-2.8V7.2l-5 1.1v9.2a3 3 0 11-2-2.8z",
  };

  export type IconName = keyof typeof PATHS;
</script>

<script lang="ts">
  let { name, size = 20 }: { name: IconName; size?: number } = $props();
</script>

<!-- What it means, the button around it has to say. -->
<svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
  <path d={PATHS[name]} />
</svg>

<style>
  svg {
    display: block;
    flex: none;
  }
</style>
