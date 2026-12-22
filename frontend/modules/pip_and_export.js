/* ==========================================================================
   МОДУЛЬ 4: МІНІ-ПЛЕЄР ПОВЕРХ ВІКОН (Picture-in-Picture) ТА ЕКСПОРТ MP3
   ========================================================================== */
window.DuApp = window.DuApp || {};

(function () {
  let pipWin = null;

  async function openMiniPipWindow() {
    if (pipWin && !pipWin.closed) {
      pipWin.focus();
      return;
    }

    try {
      if ("documentPictureInPicture" in window) {
        pipWin = await window.documentPictureInPicture.requestWindow({
          width: 390,
          height: 205,
        });
      } else {
        pipWin = window.open("", "du_mini_player", "width=400,height=220,menubar=no,toolbar=no,location=no,status=no");
      }
    } catch (e) {
      console.warn("PiP open failed:", e);
      return;
    }

    if (!pipWin) {
      const badge = document.getElementById("player-phase-badge");
      if (badge) badge.textContent = "⚠️ Браузер заблокував міні-вікно (дозволь pop-up для 127.0.0.1)";
      return;
    }
    pipWin.addEventListener("pagehide", () => {
      pipWin = null;
    });
    const doc = pipWin.document;
    doc.head.innerHTML = `
      <meta charset="UTF-8" />
      <title>Deutsch im Kontext — Міні-плеєр</title>
      <style>
        body {
          margin: 0; padding: 14px 16px;
          font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
          background: #17332b; color: #f4faf7;
          display: flex; flex-direction: column; justify-content: space-between;
          height: 100vh; box-sizing: border-box;
        }
        .phase { font-size: 11.5px; color: #f3d76b; font-weight: 700; margin-bottom: 4px; }
        .de { font-size: 17px; font-weight: 700; line-height: 1.35; margin-bottom: 5px; }
        .uk { font-size: 13px; color: #b7cec5; }
        .uk.blur { filter: blur(4px); cursor: pointer; }
        .uk.blur:hover { filter: none; }
        .bar { display: flex; align-items: center; justify-content: space-between; margin-top: 10px; gap: 8px; }
        button {
          background: rgba(255,255,255,0.14); color: #fff; border: 1px solid rgba(255,255,255,0.22);
          border-radius: 8px; padding: 6px 12px; font-weight: 700; cursor: pointer; font-size: 13px;
        }
        button.main { background: #e2c044; color: #14261f; border: none; }
      </style>
    `;
    doc.body.innerHTML = `
      <div>
        <div class="phase" id="pip-phase">Готовий до ефіру</div>
        <div class="de" id="pip-de">Натисніть ▶ для фонового прослуховування</div>
        <div class="uk blur" id="pip-uk" title="Наведи курсор, щоб підглянути переклад"></div>
      </div>
      <div class="bar">
        <div>
          <button id="pip-prev">⏮</button>
          <button id="pip-play" class="main">▶ / ⏸</button>
          <button id="pip-next">⏭</button>
        </div>
        <span style="font-size:11px; opacity:0.7;">Наведи на УКР для перекладу</span>
      </div>
    `;

    doc.getElementById("pip-prev").addEventListener("click", () => document.getElementById("btn-prev")?.click());
    doc.getElementById("pip-play").addEventListener("click", () => document.getElementById("btn-play-pause")?.click());
    doc.getElementById("pip-next").addEventListener("click", () => document.getElementById("btn-next")?.click());

    syncPipContent();
  }

  function syncPipContent() {
    if (!pipWin || pipWin.closed) return;
    const doc = pipWin.document;
    const pEl = doc.getElementById("pip-phase");
    const dEl = doc.getElementById("pip-de");
    const uEl = doc.getElementById("pip-uk");
    if (!pEl || !dEl || !uEl) return;

    pEl.textContent = document.getElementById("player-phase-badge")?.textContent || "";
    dEl.textContent = document.getElementById("player-de-text")?.textContent || "";
    uEl.textContent = document.getElementById("player-uk-text")?.textContent || "";
  }

  function initPipAndExportEvents() {
    const pipBtn = document.getElementById("btn-open-pip");
    if (pipBtn) {
      pipBtn.addEventListener("click", openMiniPipWindow);
    }

    const dlBtn = document.getElementById("btn-download-mp3");
    if (dlBtn) {
      dlBtn.addEventListener("click", () => {
        const pattern = document.getElementById("mp3-pattern-select")?.value || "random_word_3";
        const pause = document.getElementById("pause-seconds-select")?.value || "1.8";
        window.location.href = `/api/export-mp3?pattern=${encodeURIComponent(pattern)}&pause=${encodeURIComponent(pause)}`;
      });
    }
  }

  window.DuApp.pipExport = {
    init: initPipAndExportEvents,
    sync: syncPipContent,
  };
})();
