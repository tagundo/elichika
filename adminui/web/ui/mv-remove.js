/* Remove MV: pick an installed MV, review what removing it changes, confirm, remove.
   The job (adminui/tools/mv_remove.py) logs one JSON record per step: "mv-remove-review" with the
   review token, then "mv-remove-complete". Nothing is removed without a review of the same MV. */
(function (global) {
  "use strict";
  const TOOL = "remove_mv_song";
  const mounted = new WeakMap();
  function unmount(panel) { const previous = mounted.get(panel); if (previous) previous.dispose(); mounted.delete(panel); }

  function record(line) {
    // Job.log prepends an elapsed stamp; only an exact stamp or a bare JSON record is read.
    if (typeof line !== "string") return null;
    try {
      const value = JSON.parse(line.replace(/^\[\+\s*\d+(?:\.\d+)?s\]\s*/, ""));
      return value && typeof value === "object" && !Array.isArray(value) ? value : null;
    } catch (_) { return null; }
  }

  function mount(panel, options) {
    unmount(panel);
    options = options || {};
    const T = options.T || (text => text);
    const withLang = options.withLang || (url => url);
    const node = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };

    const form = node("form", "mv-remove"); form.id = "tool-form"; panel.appendChild(form);
    const field = node("div", "field"), label = node("label", "", T("Installed MV")), select = node("select");
    select.id = "mv-remove-installation"; label.htmlFor = select.id; field.append(label, select); form.appendChild(field);
    const actions = node("div", "mv-remove-actions"), review = node("button", "run-btn", T("Review removal")), reload = node("button", "", T("Reload list"));
    review.type = "submit"; review.id = "mv-remove-review"; reload.type = "button"; reload.id = "mv-remove-reload";
    actions.append(review, reload); form.appendChild(actions);
    const status = node("p", "mv-remove-status"); status.id = "mv-remove-status"; status.setAttribute("role", "status"); status.setAttribute("aria-live", "polite"); form.appendChild(status);
    const details = node("div", "removal-review mv-remove-review"); details.id = "mv-remove-details"; form.appendChild(details);
    const operationLog = node("details", "removal-log mv-remove-log"), log = node("pre"); operationLog.append(node("summary", "", T("Show the log")), log); form.appendChild(operationLog);

    let busy = false, loading = false, serial = 0, current = null;
    function controls() {
      const blocked = busy || loading || (options.isBusy && options.isBusy() && !busy);
      select.disabled = blocked; reload.disabled = blocked; review.disabled = blocked || !select.value;
      const confirm = details.querySelector("#mv-remove-confirm");
      if (confirm) confirm.disabled = blocked || !current || current.blocked.length > 0 || current.installation !== select.value;
    }
    function setBusy(value) { busy = value; if (options.onBusy) options.onBusy(value); controls(); }

    async function load() {
      const request = ++serial; loading = true; controls();
      const previous = select.value;
      status.textContent = T("Loading installed MVs…");
      try {
        const response = await fetch(withLang("/api/options/" + TOOL));
        const data = await response.json();
        if (request !== serial || !form.isConnected) return;
        if (data.error) throw new Error(data.error);
        select.replaceChildren();
        for (const option of data.options || []) {
          const n = node("option", "", option.label); n.value = option.value; n.dataset.kind = option.kind || ""; select.appendChild(n);
        }
        if (previous && [...select.options].some(option => option.value === previous)) select.value = previous;
        status.textContent = select.options.length ? "" : T("No installed MV was found.");
      } catch (error) {
        if (request === serial && form.isConnected) status.textContent = String(error.message || error);
      } finally { if (request === serial) { loading = false; controls(); } }
    }

    function run(params) {
      // One job: resolves with its records and final summary, whatever its status.
      return new Promise(async (resolve, reject) => {
        let job;
        try {
          const response = await fetch(withLang("/api/run/" + TOOL), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params) });
          job = await response.json();
          if (!response.ok || job.error || !job.job_id) throw new Error(job.error || T("The removal did not complete. Check the log."));
        } catch (error) { reject(error); return; }
        const records = [];
        // The stream stays open until the job is done, even when the panel is left (another tool, another
        // language): the caller then still clears the busy state that blocks every other tool.
        const events = new EventSource("/api/jobs/" + encodeURIComponent(job.job_id) + "/events");
        events.onmessage = event => {
          let value; try { value = JSON.parse(event.data); } catch (_) { return; }
          if (value.type === "log") {
            if (form.isConnected) log.textContent += value.line + "\n";
            const item = record(value.line);
            if (item && typeof item.event === "string" && item.installation === params.installation) records.push(item);
          } else if (value.type === "done") {
            events.close();
            resolve({ status: value.status, summary: T(value.summary || ""), records });
          }
        };
        events.onerror = () => {
          if (events.readyState === EventSource.CLOSED) { events.close(); reject(new Error(T("The removal did not complete. Check the log."))); }
          else if (form.isConnected) status.textContent = T("The connection was interrupted. Waiting for the result…");
        };
      });
    }

    function section(title, lines) {
      if (!lines.length) return null;
      const box = node("div", "mv-remove-section"); box.appendChild(node("h4", "", title));
      const list = node("ul"); for (const line of lines) list.appendChild(node("li", "", line)); box.appendChild(list);
      return box;
    }
    function tables(rows) {
      return Object.entries(rows || {}).map(([label, counts]) => label + ": " + Object.entries(counts).map(([table, count]) => table + " " + count).join(", "));
    }
    function rowKeys(keys) {
      // Which rows are removed, by key, folded away: the counts above are what most people read.
      const lines = [];
      for (const [label, byTable] of Object.entries(keys || {})) {
        for (const [table, listed] of Object.entries(byTable || {})) {
          if (!Array.isArray(listed) || !listed.length) continue;
          lines.push(label + " · " + table + ": " + listed.slice(0, 50).join(", ") + (listed.length > 50 ? ", … (+" + (listed.length - 50) + ")" : ""));
        }
      }
      if (!lines.length) return null;
      const box = node("details", "mv-remove-keys"); box.appendChild(node("summary", "", T("Removed rows")));
      const list = node("ul"); for (const line of lines) list.appendChild(node("li", "", line)); box.appendChild(list);
      return box;
    }
    function place(table) {
      // Where a costume of the MV is worn; the costume goes back to an original one there.
      if (table === "u_member") return T("Member's own costume");
      if (table === "u_live_deck") return T("Live decks");
      if (table === "u_live_mv_deck" || table === "u_live_mv_deck_custom") return T("MV decks of other songs");
      if (table === "u_last_play_live_difficulty_deck") return T("Last played decks of other songs");
      return table;
    }
    function size(bytes) {
      if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + " MB";
      return Math.max(1, Math.round(bytes / 1024)) + " KB";
    }
    function show(item) {
      details.replaceChildren();
      const view = item.summary;
      details.appendChild(node("h3", "", view.title + " · " + view.liveId));
      if (view.source === "derived") details.appendChild(node("p", "mv-remove-note", T("No install record was found for this MV, so what it added was worked out from its song ID.")));
      if (view.source === "pack") details.appendChild(node("p", "mv-remove-note", T("No install record was found for this MV, so its MV file was used: ") + (view.packFile || "")));
      if (view.kind === "incomplete") details.appendChild(node("p", "mv-remove-note", T("This installation did not finish. Only what it added is removed.")));
      const cleanup = view.kind === "cleanup";
      if (cleanup) details.appendChild(node("p", "mv-remove-note", T("This MV was already removed, but some of its files are still here. Finishing the clean-up deletes them and moves its MV files into its backup. Nothing else changes.")));
      details.appendChild(node("h3", "", T("What is removed")));
      const library = new Set(view.library || []);
      const parts = [
        section(T("Game data"), tables(view.rows)),
        rowKeys(view.rowKeys),
        section(T("Files"), view.files || []),
        section(T("MV files moved to the backup"), (view.packs.move || []).map(pack => "static/" + pack)),
        section(T("Player data"), Object.entries(view.users || {}).map(([table, count]) => table + " " + count)),
        section(T("Costume changes"), (view.costumes || []).map(change => place(change.table) + ": " +
          (change.fromName || change.from) + " → " + (change.toName || change.to) + " (" + change.count + ")")),
      ];
      for (const part of parts) if (part) details.appendChild(part);
      const kept = [
        section(T("Kept because another MV uses it."), (view.kept || []).filter(item => !library.has(item)).concat((view.packs.kept || []).map(pack => "static/" + pack))),
        section(T("SIFAC stage library files are shared, so they are not removed."), [...library]),
        section(T("MV files left alone because it is not known which MV they came from"), (view.packs.unclaimed || []).map(pack => "static/" + pack)),
      ].filter(Boolean);
      if (kept.length) { details.appendChild(node("h3", "", T("What is kept"))); for (const part of kept) details.appendChild(part); }
      if (item.blocked.length) {
        const box = node("div", "mv-remove-blocked"); box.setAttribute("role", "alert");
        box.appendChild(node("p", "", T("Removal blocked: ")));
        const list = node("ul"); for (const reason of item.blocked) list.appendChild(node("li", "", reason)); box.appendChild(list);
        details.appendChild(box);
      }
      if (!cleanup) details.appendChild(node("p", "mv-remove-note", T("The game data and player data are backed up first. Nothing else is changed.")));
      const confirm = node("button", "run-btn danger", cleanup ? T("Finish the clean-up") : T("Remove this MV")); confirm.type = "button"; confirm.id = "mv-remove-confirm";
      confirm.addEventListener("click", () => ask(item));
      details.appendChild(confirm);
      controls();
    }

    function ask(item) {
      // An in-page dialog: Cancel, or Remove with the reviewed token.
      if (busy || !current || current !== item || item.blocked.length) return;
      const dialog = node("dialog", "original-confirm mv-remove-dialog"); dialog.id = "mv-remove-dialog";
      const cleanup = item.summary.kind === "cleanup";
      dialog.appendChild(node("p", "", (cleanup ? T("Delete the files “{title}” left behind?") : T("Remove “{title}”? A backup is kept, so you can restore it later.")).replace("{title}", item.summary.title)));
      const buttons = node("div", "original-confirm-actions"), cancel = node("button", "", T("Cancel")), remove = node("button", "danger", cleanup ? T("Finish the clean-up") : T("Remove this MV"));
      cancel.type = remove.type = "button"; cancel.id = "mv-remove-dialog-cancel"; remove.id = "mv-remove-dialog-remove";
      buttons.append(cancel, remove); dialog.appendChild(buttons); form.appendChild(dialog);
      const close = () => { if (dialog.open) dialog.close(); dialog.remove(); };
      cancel.addEventListener("click", close);
      dialog.addEventListener("cancel", close);
      remove.addEventListener("click", () => { close(); removeReviewed(item); });
      if (typeof dialog.showModal === "function") dialog.showModal(); else dialog.setAttribute("open", "");
      cancel.focus();
    }

    async function startReview() {
      if (busy || loading || !select.value) return;
      const installation = select.value;
      current = null; details.replaceChildren(); log.textContent = "";
      setBusy(true); status.textContent = T("Reviewing…");
      try {
        const result = await run({ installation, action: "preview" });
        if (!form.isConnected) return;
        const item = result.records.find(value => value.event === "mv-remove-review" && value.action_performed === false &&
          typeof value.review_token === "string" && /^[0-9a-f]{64}$/.test(value.review_token) && value.summary && Array.isArray(value.blocked));
        status.textContent = result.summary;
        if (result.status === "done" && item && select.value === installation) { current = item; show(item); }
        else operationLog.open = result.status !== "done";
      } catch (error) { if (form.isConnected) { status.textContent = String(error.message || error); operationLog.open = true; } }
      finally { setBusy(false); }
    }

    async function removeReviewed(item) {
      if (busy || current !== item || select.value !== item.installation) return;
      setBusy(true); status.textContent = T("Removing…");
      try {
        const result = await run({ installation: item.installation, action: "remove", review_token: item.review_token });
        if (!form.isConnected) return;
        const done = result.records.find(value => value.event === "mv-remove-complete" && value.status === "removed" && value.action_performed === true);
        current = null; details.replaceChildren();
        const box = node("div", "mv-remove-result"); box.id = "mv-remove-result"; box.setAttribute("role", "status");
        box.appendChild(node("p", "", result.summary));
        if (result.status === "done" && done) {
          if (done.backup) box.appendChild(node("p", "", T("Backup: ") + done.backup));
          if (typeof done.freed_bytes === "number" && done.freed_bytes > 0) box.appendChild(node("p", "", T("Space freed: ") + size(done.freed_bytes)));
          for (const warning of done.warnings || []) box.appendChild(node("p", "mv-remove-warning", warning));
        } else operationLog.open = true;
        details.appendChild(box); status.textContent = "";
      } catch (error) { if (form.isConnected) { status.textContent = String(error.message || error); operationLog.open = true; } }
      finally { setBusy(false); if (form.isConnected) await load(); }
    }

    select.addEventListener("change", () => { current = null; details.replaceChildren(); controls(); });
    reload.addEventListener("click", () => load());
    form.addEventListener("submit", event => { event.preventDefault(); startReview(); });
    function runningChanged() {
      if (!form.isConnected) global.removeEventListener("elichika-admin-running-changed", runningChanged);
      else controls();
    }
    global.addEventListener("elichika-admin-running-changed", runningChanged);
    load();
    const api = {
      reload: load,
      getState: () => ({ busy, loading, installation: select.value, reviewed: current ? current.installation : null }),
      dispose: () => { serial += 1; global.removeEventListener("elichika-admin-running-changed", runningChanged); },
    };
    mounted.set(panel, api);
    return api;
  }
  global.MvRemovePanel = { mount, unmount };
})(window);
