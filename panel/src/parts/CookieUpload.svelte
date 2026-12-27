<script lang="ts">
  import { objectionTo, stateOf, upload } from "../lib/cookies.svelte";
  import { sizeOf, whenOf } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { now } from "../lib/now.svelte";
  import Text from "./Text.svelte";

  /** `heading` is only to read: for whoever is led here. */
  let { heading = $bindable() }: { heading?: HTMLElement | undefined } = $props();

  let input: HTMLInputElement;
  let area: HTMLButtonElement;
  let chosen = $state.raw<File | null>(null);
  let objection = $state<string | null>(null);
  let isOver = $state(false); // a file is held over the area

  const known = $derived(stateOf(live.health, now.today));
  const changedAt = $derived(live.health?.cookies.changed_at);
  const isShared = $derived((live.boot?.guilds.length ?? 0) > 1);
  const isRunning = $derived(upload.step !== null);
  $effect(() => () => upload.forget());

  function choose(files: ArrayLike<File> | null | undefined) {
    if (isRunning || !files?.length) return;
    objection = objectionTo(files, live.boot?.max_upload ?? null);
    chosen = objection === null ? files[0]! : null;
    upload.forget();
  }

  function take() {
    choose(input.files);
    input.value = ""; // the same file can be chosen again
  }

  function drop(event: DragEvent) {
    isOver = false;
    const entry = event.dataTransfer?.items[0]?.webkitGetAsEntry?.();
    if (!entry?.isDirectory) return choose(event.dataTransfer?.files);
    chosen = null;
    objection = "Bu bir klasör. İçindeki cookies.txt dosyasını bırak.";
  }

  function send() {
    if (!chosen) return;
    void upload.send(chosen);
    letGo();
  }

  function letGo() {
    chosen = null;
    area.focus(); // the button that was pressed is gone
  }

  /** A file that misses the area would be opened by the browser, and shown. */
  function guard(event: DragEvent) {
    if (event.dataTransfer?.types.includes("Files")) event.preventDefault();
  }
</script>

<svelte:window ondragover={guard} ondrop={guard} />

<section aria-labelledby="cookies">
  <h2 id="cookies" tabindex="-1" bind:this={heading}>YouTube çerezi</h2>
  {#if isShared}<p class="mute">Bütün sunucular için geçerli.</p>{/if}
  <div role="status">
    <p class={["state", known.isBad && "bad"]}>{known.text}</p>
    {#if changedAt}
      <p class="mute">Dosyanın son değişimi: {whenOf(changedAt * 1000, now.today)}.</p>
    {/if}
  </div>

  <input
    bind:this={input}
    type="file"
    accept=".txt,text/plain"
    aria-label="Çerez dosyası"
    hidden
    onchange={take}
  />
  <button
    bind:this={area}
    class={["area", isOver && "over"]}
    aria-disabled={isRunning}
    onclick={() => isRunning || input.click()}
    ondragover={() => (isOver = !isRunning)}
    ondragleave={() => (isOver = false)}
    ondrop={drop}
  >
    {#if isRunning}Yeni dosya deneniyor{:else}cookies.txt dosyasını seç ya da buraya bırak{/if}
  </button>

  {#if chosen}
    <div class="chosen">
      <p>
        <span dir="auto">{chosen.name}</span> <span class="mute digits">{sizeOf(chosen.size)}</span>
      </p>
      <div class="buttons">
        <button class="pill" onclick={letGo}>Vazgeç</button>
        <button
          class="pill on"
          disabled={live.status !== "open"}
          onclick={send}
          {@attach (button) => button.focus()}>Yükle ve dene</button
        >
      </div>
    </div>
  {/if}
  <div class="outcome" role="status">
    {#if upload.step === "sending"}
      <p>Bot dosyayı YouTube'da deniyor, birkaç dakika sürebilir. Sayfadan çıkabilirsin.</p>
    {:else if upload.step === "unsure"}
      <p>
        Bağlantı koptu. Dosya bota ulaştıysa bot onu denemeyi sürdürüyor. Yeniden yüklemen
        gerekmez, sonuç burada görünür.
      </p>
    {:else if objection !== null}
      <p class="bad">{objection}</p>
    {:else if upload.result}
      <p class={[upload.result.isRefused && "bad"]}><Text text={upload.result.text} /></p>
    {/if}
  </div>

  <h3>Dosya nasıl alınır?</h3>
  <ol>
    <li>Firefox'ta ya da gizli bir pencerede YouTube'da oturum aç.</li>
    <li>Çerezleri Netscape biçiminde dışa aktar, dosyanın adı cookies.txt olsun.</li>
    <li>Oturumdan çıkmadan pencereyi kapat. Açık kalırsa YouTube çerezleri yeniler, dosya eskir.</li>
  </ol>
  <p class="mute">
    Çerezler hesabının oturumudur, dosyayı kimseyle paylaşma. Bot içeriğini hiçbir yerde göstermez.
    YouTube yeni dosyayı geçersiz sayarsa bot eskisini kullanmaya devam eder.
  </p>
</section>

<style>
  h2 {
    scroll-margin-top: 16px;
  }

  p,
  li {
    overflow-wrap: anywhere;
  }

  .state {
    margin-top: 6px;
  }

  .bad {
    color: var(--bad);
  }

  .area {
    width: 100%;
    min-height: 88px;
    margin-top: 12px;
    padding: 12px 18px;
    border-radius: 22px;
    background: var(--veil);
  }

  .area[aria-disabled="true"] {
    color: var(--mute);
    cursor: default;
  }

  .over {
    background: var(--track);
  }

  @media (hover: hover) {
    .area:hover:not([aria-disabled="true"]) {
      background: var(--track);
    }
  }

  .chosen,
  .buttons {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }

  .chosen {
    margin-top: 10px;
  }

  .chosen p {
    flex: 1 1 200px;
    min-width: 0;
  }

  .outcome p {
    margin-top: 10px;
  }

  h3 {
    margin: 18px 0 4px;
    font-size: var(--body);
    font-weight: 600;
  }

  ol {
    padding-inline-start: 20px;
    list-style: decimal;
  }

  li {
    padding: 2px 0;
  }

  ol + p {
    margin-top: 8px;
  }
</style>
