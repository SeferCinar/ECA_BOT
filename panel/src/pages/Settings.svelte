<script module lang="ts">
  let arrived = -1; // the visit that was led to the cookies: this page is made anew for each server
</script>

<script lang="ts">
  import { tick } from "svelte";
  import { fadeOf, fadeSaid, whenOf } from "../lib/format";
  import { live } from "../lib/live.svelte";
  import { now } from "../lib/now.svelte";
  import { route } from "../lib/route.svelte";
  import { openSettings, optionsOf, peopleOf, settings } from "../lib/settings.svelte";
  import type { SettingKey } from "../lib/types";
  import CookieUpload from "../parts/CookieUpload.svelte";
  import Failure from "../parts/Failure.svelte";
  import Recaps from "../parts/Recaps.svelte";
  import SettingChoice from "../parts/SettingChoice.svelte";
  import SettingSlider from "../parts/SettingSlider.svelte";
  import SettingSwitch from "../parts/SettingSwitch.svelte";
  import SettingText from "../parts/SettingText.svelte";
  import Waiting from "../parts/Waiting.svelte";

  const LAST = "Son komutun yazıldığı kanal";
  const ZONES = Intl.supportedValuesOf?.("timeZone") ?? []; // older browsers have no list

  // Without a server there are only those of the bot.
  const hasGuild = $derived(live.guild !== "0");
  $effect(() => {
    if (hasGuild) openSettings();
  });
  const view = $derived(hasGuild ? settings.answer : null);
  const guilds = $derived(live.boot?.guilds ?? []);
  const channelsFor = (key: SettingKey) => (chosen: string | null) =>
    optionsOf(view?.text_channels ?? [], key, chosen, live.discord === true);

  // The strip about YouTube leads to the cookies, also if this page is open already.
  let cookies = $state<HTMLElement>();
  $effect(() => {
    const { visit } = route;
    if (route.query.get("section") !== "cookies" || visit === arrived) return;
    if (hasGuild && settings.isOpen) return; // what comes above it would push it away
    arrived = visit;
    // Later, as the App goes to the top first.
    void tick().then(() => {
      cookies?.scrollIntoView();
      cookies?.focus({ preventScroll: true });
    });
  });
</script>

<div class="page">
  <h1>Ayarlar</h1>
  {#if guilds.length > 1}
    <p class="mute" dir="auto">{guilds.find(({ id }) => id === live.guild)?.name}</p>
  {/if}

  <p class="unseen" role="status">
    {#if view}Ayarlar yüklendi{:else if hasGuild && settings.isOpen}Yükleniyor{/if}
  </p>
  {#if !hasGuild}
    <p class="mute">
      {live.discord
        ? "Bot hiçbir sunucuda değil. Bir sunucuya davet edince öbür ayarlar da burada görünür."
        : "Discord'a bağlanılamadı. Bağlanınca öbür ayarlar da burada görünür."}
    </p>
  {:else if settings.failure !== null}
    <Failure text={settings.failure} onretry={() => settings.again()} />
  {:else if !view}
    <Waiting of="songs" count={8} />
  {:else}
    <section aria-labelledby="playing">
      <h2 id="playing">Çalma</h2>
      <SettingSlider
        key="crossfade"
        hint="Bir şarkı biterken sonraki başlar."
        textOf={fadeOf}
        saidOf={fadeSaid}
      />
      <SettingSwitch key="normalize" hint="Bütün şarkılar aynı yükseklikte çalar." />
      <SettingSwitch key="autoplay" hint="Kuyruk bitince benzer şarkılarla sürer." />
    </section>

    <section aria-labelledby="channel">
      <h2 id="channel">Kanal</h2>
      <SettingText
        key="leave_after"
        unit="dakika"
        hint="Ses kanalında kimse kalmayınca bu kadar bekler, 0 ise hiç ayrılmaz."
      />
      <SettingChoice
        key="leave_channel"
        none="Yok, mesaj yazılmaz"
        options={channelsFor("leave_channel")}
      />
      <SettingText
        key="leave_message"
        isLong
        hint={"{channel} yerine kanalın adı, {minutes} yerine dakika yazılır."}
      />
      <SettingChoice
        key="card_channel"
        hint="Çalan şarkıyı ve düğmelerini gösteren mesaj burada durur."
        none={LAST}
        options={channelsFor("card_channel")}
      />
    </section>

    <Recaps channels={channelsFor("recap_channel")} />

    <section aria-labelledby="alerts">
      <h2 id="alerts">Uyarılar</h2>
      <SettingChoice
        key="alert_channel"
        hint="YouTube sorunları buraya yazılır. Bir kanal seç: seçmezsen uyarılar, bot her yeniden başladığında Discord'da ilk komut kullanılana kadar bekler."
        none={LAST}
        options={channelsFor("alert_channel")}
      />
      <SettingChoice
        key="alert_user"
        hint="Listede bu sunucuda şarkı eklemiş olanlar var."
        none="Kimse"
        options={(chosen) => peopleOf(view.people, chosen)}
      />
    </section>
  {/if}

  <CookieUpload bind:heading={cookies} />

  <section aria-labelledby="care">
    <h2 id="care">Bakım</h2>
    {#if view}
      <SettingText key="log_days" unit="gün" />
      <SettingText
        key="timezone"
        proposals={ZONES}
        hint="İstatistikteki günler ve saatler buna göre ayrılır, özetler de bu saate göre gider."
      />
    {/if}
    {#if live.boot}
      <p class="mute">
        Sürüm {live.boot.version}. Son başlangıç: {whenOf(live.boot.started_at * 1000, now.today)}.
      </p>
    {/if}
  </section>
</div>

<style>
  .page {
    max-width: 720px;
  }

  .page > .mute {
    margin-top: 6px;
    overflow-wrap: anywhere;
  }

  .page :global(section) {
    margin-top: 28px;
  }

  .page :global(h2) {
    margin-bottom: 4px;
  }

  section > p {
    margin-top: 8px;
  }
</style>
