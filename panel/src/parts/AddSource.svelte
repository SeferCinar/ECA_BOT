<script lang="ts">
  import { keepSource } from "../lib/answers";
  import { asks } from "../lib/asks.svelte";

  /** Adds a list of YouTube by its link. For the inside of a dialog. */
  let { ask }: { ask: object } = $props();

  const WAYS = [
    {
      way: "link",
      label: "Bağlı kalsın",
      text: "Liste YouTube'da değişince burada da değişir, burada düzenlenemez.",
    },
    {
      way: "import",
      label: "Şarkılarını kopyala",
      text: "Bir kez kopyalanır ve burada düzenlenir; bu adda bir liste varsa sonuna eklenir.",
    },
  ] as const;

  let link = $state("");
  let name = $state("");
  let way = $state<"link" | "import">("link");
  let isBusy = $state(false);
  const isReady = $derived(!!link.trim() && !!name.trim());

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    if (isBusy || !isReady) return;
    isBusy = true;
    await keepSource(ask, way, link.trim(), name.trim());
    isBusy = false;
  }
</script>

<h2>YouTube listesi ekle</h2>
<form onsubmit={submit}>
  <label>
    <span class="mute">Liste ya da albüm linki</span>
    <!-- svelte-ignore a11y_autofocus -->
    <input
      class="field"
      bind:value={link}
      autofocus
      inputmode="url"
      autocomplete="off"
      autocapitalize="off"
      spellcheck="false"
      enterkeyhint="next"
    />
  </label>
  <label>
    <span class="mute">Liste adı</span>
    <input class="field" bind:value={name} autocomplete="off" enterkeyhint="done" />
  </label>
  <fieldset>
    <legend class="mute">Şarkıları</legend>
    {#each WAYS as { way: value, label, text } (value)}
      <label class="way">
        <input type="radio" name="way" {value} bind:group={way} />
        <span>
          {label}
          <span class="mute">{text}</span>
        </span>
      </label>
    {/each}
  </fieldset>
  <p class="mute" role="status">{isBusy ? "Liste YouTube'dan alınıyor." : ""}</p>
  <div class="buttons">
    <button class="pill" type="button" onclick={() => asks.end(ask)}>Vazgeç</button>
    <button class="pill on" disabled={isBusy || !isReady}>Ekle</button>
  </div>
</form>

<style>
  form {
    display: grid;
    gap: 14px;
    margin-top: 14px;
  }

  label {
    display: grid;
    gap: 6px;
  }

  .field {
    min-height: 44px;
    background: var(--track);
  }

  fieldset {
    min-width: 0;
    margin: 0;
    padding: 0;
    border: 0;
  }

  legend {
    padding: 0;
  }

  .way {
    grid-template-columns: auto minmax(0, 1fr);
    gap: 10px;
    padding: 8px 0;
    cursor: pointer;
  }

  .way input {
    width: 18px;
    height: 18px;
    margin: 2px 0 0;
    accent-color: var(--ink);
  }

  .way .mute {
    display: block;
  }

  p:empty {
    display: none;
  }

  .buttons {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    justify-content: flex-end;
  }
</style>
