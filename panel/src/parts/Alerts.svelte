<script lang="ts">
  import { live } from "../lib/live.svelte";
  import { hrefOf } from "../lib/route.svelte";

  interface Alert {
    title: string;
    text: string;
    /** A button that loads the page again. */
    reload?: string;
    link?: { label: string; href: string };
  }

  const PROBLEMS: Record<string, string> = {
    cookies: "YouTube çerezi geçersiz",
    bot_check: "YouTube bot doğrulaması istiyor",
    blocked: "YouTube botu engelliyor",
  };

  // They stay until what they tell of is over.
  const alerts = $derived.by((): Alert[] => {
    // Without a connection nobody knows how the rest is by now.
    if (live.status === "expired") {
      const text = "Yeniden giriş yapmak için sayfayı yenile.";
      return [{ title: "Oturum doldu", text, reload: "Sayfayı yenile" }];
    }
    if (live.status === "lost") {
      return [{ title: "Bota ulaşılamıyor", text: "Yeniden deneniyor." }];
    }
    const found: Alert[] = [];
    if (live.outdated) {
      const text = "Bot güncellendi.";
      found.push({ title: "Panelin yeni sürümü var", text, reload: "Yeni sürümü aç" });
    }
    if (live.guild !== "0" && live.discord === false) {
      found.push({ title: "Discord bağlantısı koptu", text: "Bot yeniden bağlanmayı deniyor." });
    }
    // Null stands for "all is well" as well as for "not known yet".
    const problem = live.health?.problem ?? null;
    if (problem !== null) {
      found.push({
        title: PROBLEMS[problem] ?? "YouTube ile sorun var",
        text: "Bazı şarkılar açılmayabilir.",
        link: { label: "Çerez yükle", href: hrefOf("settings") },
      });
    }
    return found;
  });
</script>

<div class="alerts" role="status">
  {#each alerts as alert (alert.title)}
    <div class="alert">
      <p><b>{alert.title}</b> <span>{alert.text}</span></p>
      {#if alert.reload}
        <button onclick={() => location.reload()}>{alert.reload}</button>
      {/if}
      {#if alert.link}<a href={alert.link.href}>{alert.link.label}</a>{/if}
    </div>
  {/each}
</div>

<style>
  .alerts {
    display: grid;
    gap: 8px;
  }

  .alert {
    display: flex;
    gap: 12px;
    align-items: center;
    justify-content: space-between;
    min-height: 46px;
    padding: 7px 7px 7px 18px;
    border-radius: 23px;
    background: var(--strip);
    color: var(--strip-ink);
  }

  .alert:first-child {
    margin-top: var(--gap);
  }

  b {
    margin-inline-end: 6px;
  }

  button,
  a {
    display: flex;
    flex: none;
    align-items: center;
    min-height: max(32px, var(--touch) - 4px);
    padding: 0 14px;
    border-radius: 20px;
    background: var(--strip-ink);
    color: var(--strip);
    font-weight: 600;
    text-decoration: none;
  }

  @media (hover: hover) {
    button:hover,
    a:hover {
      opacity: 0.86;
    }
  }

  .alert :focus-visible {
    outline-color: var(--strip-ink);
  }
</style>
