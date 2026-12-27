<script lang="ts" module>
  export const WAYS = {
    link: {
      title: "Listeyi bağla",
      action: "Bağla",
      text: "Şarkılar YouTube'dan gelir: liste orada değişince burada da değişir.",
    },
    import: {
      title: "Kayıtlı listeye aktar",
      action: "Aktar",
      text: "Şarkılar kopyalanır. Bu adda kayıtlı bir liste varsa sonuna eklenir.",
    },
    copy: {
      title: "Düzenlenebilir kopya oluştur",
      action: "Kopya oluştur",
      text: "Şarkılar kayıtlı bir listeye kopyalanır. Bağlı liste yerinde kalır.",
    },
  };
</script>

<script lang="ts">
  import { keepList } from "../lib/answers";
  import { asks, type AskName } from "../lib/asks.svelte";
  import { cutName } from "../lib/lists.svelte";
  import NameForm from "./NameForm.svelte";

  /** Asks for the name under which a list of YouTube is kept. For the inside of a dialog. */
  let { ask }: { ask: AskName } = $props();

  const way = $derived(WAYS[ask.way]);
  const proposal = $derived(cutName(ask.list.title));
</script>

<h2>{way.title}</h2>
<p class="mute">{way.text}</p>
<NameForm
  label="Liste adı"
  {proposal}
  action={way.action}
  isFirst
  onname={(name) => keepList(ask, name)}
  oncancel={() => asks.end(ask)}
/>
