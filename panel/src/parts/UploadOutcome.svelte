<script lang="ts">
  import { upload } from "../lib/cookies.svelte";
  import Text from "./Text.svelte";

  interface Props {
    /** Why the chosen file cannot be sent. */
    objection: string | null;
    /** The button that was pressed is gone. */
    onstop: () => void;
  }

  /** How it goes with the upload of the cookies, and how it ended. */
  let { objection, onstop }: Props = $props();

  function stop() {
    upload.stop();
    onstop();
  }
</script>

<div role="status">
  {#if upload.step === "sending"}
    <p>Bot dosyayı YouTube'da deniyor, birkaç dakika sürebilir. Sayfadan çıkabilirsin.</p>
  {:else if upload.step === "unsure"}
    <p>Bağlantı koptu. Dosyanın bota ulaşıp ulaşmadığı birazdan belli olur.</p>
  {:else if upload.step === "trying"}
    <p>
      Bağlantı koptu ama dosya bota ulaştı, bot onu deniyor. Yeniden yüklemen gerekmez, sonuç burada
      görünür.
    </p>
  {:else if objection !== null}
    <p class="bad">{objection}</p>
  {:else if upload.result}
    <p class={[upload.result.isRefused && "bad"]}><Text text={upload.result.text} /></p>
  {/if}
</div>
{#if upload.step === "unsure" || upload.step === "trying"}
  <button class="pill" onclick={stop}>Beklemeyi bırak</button>
{/if}

<style>
  p,
  button {
    margin-top: 10px;
  }

  p {
    overflow-wrap: anywhere;
  }

  .bad {
    color: var(--bad);
  }
</style>
