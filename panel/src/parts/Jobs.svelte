<script lang="ts">
  import { whenOf } from "../lib/format";
  import { elapsedOf, jobOf } from "../lib/jobs";
  import { live } from "../lib/live.svelte";
  import { now } from "../lib/now.svelte";
  import { hrefOf } from "../lib/route.svelte";
  import Text from "./Text.svelte";

  const MOST = 3; // titles of songs that are saved

  // Without a connection nobody knows what is still running.
  const jobs = $derived(live.status === "open" ? live.jobs : null);
  const running = $derived(jobs?.running ?? []);
  const saving = $derived(jobs?.saving ?? []);
  const error = $derived(jobs?.last_error ?? null);
</script>

<!-- What the bot does besides playing. If there is nothing to tell, there is nothing. -->
{#if running.length || saving.length || error}
  <section class="jobs" aria-label="Şu an yapılan">
    {#if running.length || saving.length}
      <h2>Şu an yapılan</h2>
      <ul>
        {#each running as job, index (index)}
          <li>
            <span class="what">
              {jobOf(job.name)}
              {#if job.title}<span class="line mute" dir="auto">{job.title}</span>{/if}
            </span>
            <span class="mute digits">{elapsedOf(job.seconds, live.jobsAt, now.moment)}</span>
          </li>
        {/each}
        {#each saving.slice(0, MOST) as title, index (index)}
          <li>
            <span class="what">
              {index ? "MP3 için sırada" : "MP3 kaydediliyor"}
              <span class="line mute" dir="auto">{title}</span>
            </span>
          </li>
        {/each}
      </ul>
      {#if saving.length > MOST}
        <p class="mute">Kaydedilecek {saving.length - MOST} şarkı daha var.</p>
      {/if}
    {/if}
    {#if error}
      <p class="mute">
        Son hata, <span class="digits">{whenOf(error.ts * 1000, now.today)}</span>
        <a href={hrefOf("logs", { level: "warning" })}>Loglarda gör</a>
      </p>
      <p class="error" title={error.message}><Text text={error.message} /></p>
    {/if}
  </section>
{/if}

<style>
  .jobs {
    font-size: var(--small);
  }

  h2 {
    font-size: var(--body);
  }

  ul {
    margin-bottom: 6px;
  }

  li {
    display: flex;
    gap: var(--gap);
    justify-content: space-between;
    padding: 4px 0;
  }

  .what {
    min-width: 0;
  }

  .digits {
    flex: none;
  }

  a {
    display: inline-flex;
    align-items: center;
    min-height: var(--touch);
    margin-inline-start: 8px;
  }

  .error {
    display: -webkit-box;
    overflow: hidden;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 3;
    line-clamp: 3;
    overflow-wrap: anywhere;
  }
</style>
