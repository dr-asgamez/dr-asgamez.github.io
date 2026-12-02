/* Veille Pneumologie — interactions côté navigateur (thème, lecture, favoris, filtres, exports). */
(function () {
  "use strict";
  var store = {
    get: function (k, d) { try { var v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
  };

  /* ---- Thème et mode lecture ------------------------------------------------ */
  var root = document.documentElement;
  var themeBtn = document.getElementById("theme-toggle");
  if (themeBtn) themeBtn.addEventListener("click", function () {
    var t = root.dataset.theme === "dark" ? "light" : "dark";
    root.dataset.theme = t;
    try { localStorage.setItem("theme", t); } catch (e) {}
  });
  var readBtn = document.getElementById("reading-toggle");
  function applyReading(on) {
    document.body.classList.toggle("reading", on);
    if (readBtn) readBtn.setAttribute("aria-pressed", String(on));
  }
  applyReading(store.get("reading", false));
  if (readBtn) readBtn.addEventListener("click", function () {
    var on = !document.body.classList.contains("reading");
    store.set("reading", on);
    applyReading(on);
  });

  /* ---- Favoris ----------------------------------------------------------------- */
  var favs = new Set(store.get("favs", []));
  function saveFavs() { store.set("favs", Array.from(favs)); }
  function paintStar(btn) {
    var on = favs.has(btn.dataset.fav);
    btn.setAttribute("aria-pressed", String(on));
    btn.textContent = on ? "★" : "☆";
    btn.setAttribute("aria-label", on ? "Retirer des favoris" : "Ajouter aux favoris");
  }
  function paintAllStars(scope) { (scope || document).querySelectorAll("[data-fav]").forEach(paintStar); }
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("[data-fav]");
    if (!btn) return;
    var id = btn.dataset.fav;
    if (favs.has(id)) favs.delete(id); else favs.add(id);
    saveFavs();
    document.querySelectorAll('[data-fav="' + CSS.escape(id) + '"]').forEach(paintStar);
    lists.forEach(function (l) { if (l.mode === "favorites") l.render(true); });
  });
  paintAllStars();

  var favExport = document.getElementById("fav-export");
  if (favExport) favExport.addEventListener("click", function () {
    download("favoris-veille-pneumo.json", JSON.stringify(Array.from(favs), null, 1), "application/json");
  });
  var favImport = document.getElementById("fav-import");
  if (favImport) favImport.addEventListener("change", function () {
    var f = favImport.files && favImport.files[0];
    if (!f) return;
    f.text().then(function (txt) {
      var arr = JSON.parse(txt);
      if (!Array.isArray(arr)) throw new Error("format");
      arr.forEach(function (id) { if (typeof id === "string") favs.add(id); });
      saveFavs();
      paintAllStars();
      lists.forEach(function (l) { l.render(true); });
    }).catch(function () { alertBox("Fichier non reconnu : il doit contenir une liste d'identifiants exportée depuis cette page."); });
  });

  /* ---- Utilitaires ------------------------------------------------------------- */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmtDate(iso) {
    if (!iso) return "non précisée";
    if (/^\d{4}$/.test(iso)) return iso;
    var d = new Date(iso.length === 7 ? iso + "-01T12:00:00Z" : iso.length === 10 ? iso + "T12:00:00Z" : iso);
    if (isNaN(d)) return iso;
    var opts = iso.length === 7 ? { month: "short", year: "numeric" } : { day: "numeric", month: "short", year: "numeric" };
    opts.timeZone = "Europe/Paris";
    return new Intl.DateTimeFormat("fr-FR", opts).format(d);
  }
  function download(name, content, type) {
    var blob = new Blob([content], { type: type + ";charset=utf-8" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
  }
  function alertBox(msg) {
    var p = document.createElement("p");
    p.className = "banner banner-warn";
    p.setAttribute("role", "status");
    p.textContent = msg;
    var main = document.getElementById("contenu");
    main.insertBefore(p, main.firstChild);
  }
  var anchor = function (id) { return "i-" + id.replace(/[^a-zA-Z0-9]/g, "-"); };

  /* ---- Exports BibTeX / RIS ---------------------------------------------------- */
  function bibKey(c) {
    var first = (c.authors && c.authors[0] ? c.authors[0].split(" ")[0] : "ref").replace(/[^A-Za-z]/g, "");
    return (first || "ref") + (c.year || "") + (c.pmid ? "_" + c.pmid : "");
  }
  function bibEsc(s) { return String(s || "").replace(/[{}]/g, ""); }
  function toBibtex(list) {
    return list.map(function (c) {
      var f = ["  title = {" + bibEsc(c.title) + "}"];
      if (c.authors && c.authors.length) f.push("  author = {" + c.authors.map(bibEsc).join(" and ") + "}");
      if (c.journal) f.push("  journal = {" + bibEsc(c.journal) + "}");
      if (c.year) f.push("  year = {" + c.year + "}");
      if (c.doi) f.push("  doi = {" + c.doi + "}");
      if (c.pmid) f.push("  pmid = {" + c.pmid + "}");
      f.push("  url = {" + c.url + "}");
      var type = c.type === "pubmed" ? "article" : "misc";
      return "@" + type + "{" + bibKey(c) + ",\n" + f.join(",\n") + "\n}";
    }).join("\n\n") + "\n";
  }
  function toRis(list) {
    return list.map(function (c) {
      var l = ["TY  - " + (c.type === "pubmed" ? "JOUR" : "ELEC")];
      l.push("TI  - " + c.title);
      (c.authors || []).forEach(function (a) { l.push("AU  - " + a); });
      if (c.journal) l.push("JO  - " + c.journal);
      if (c.journal_abbr) l.push("J2  - " + c.journal_abbr);
      if (c.year) l.push("PY  - " + c.year);
      if (c.doi) l.push("DO  - " + c.doi);
      if (c.pmid) l.push("AN  - PMID:" + c.pmid);
      l.push("UR  - " + c.url);
      l.push("ER  - ");
      return l.join("\r\n");
    }).join("\r\n\r\n") + "\r\n";
  }
  function citeFromMin(m) {
    return { id: m.id, title: m.t, authors: m.an > m.a.length ? m.a.concat(["et al."]) : m.a, journal: m.jf || m.j,
      journal_abbr: m.j, year: m.y, pmid: m.p, doi: m.doi, url: m.u, type: m.s };
  }
  function exportList(kind, cites) {
    if (!cites.length) { alertBox("Aucun item à exporter avec les filtres actuels."); return; }
    if (kind === "bibtex") download("veille-pneumo.bib", toBibtex(cites), "application/x-bibtex");
    else download("veille-pneumo.ris", toRis(cites), "application/x-research-info-systems");
  }

  /* ---- Listes rendues côté navigateur ------------------------------------------- */
  var labels = {};
  try { labels = JSON.parse((document.getElementById("patho-labels") || {}).textContent || "{}"); } catch (e) {}
  var lists = [];
  var PAGE = 50;

  function cardHtml(m) {
    var authors = m.a.join(", ") + (m.an > m.a.length ? " et al." : "");
    var ids = [];
    if (m.p) ids.push('<a href="https://pubmed.ncbi.nlm.nih.gov/' + esc(m.p) + '/" rel="noopener">PMID ' + esc(m.p) + "</a>");
    if (m.doi) ids.push('<a href="https://doi.org/' + esc(m.doi) + '" rel="noopener">DOI ' + esc(m.doi) + "</a>");
    if (m.n) ids.push('<a href="https://clinicaltrials.gov/study/' + esc(m.n) + '" rel="noopener">' + esc(m.n) + "</a>");
    if (m.w) ids.push('<a href="/archives/' + esc(m.w) + "/#" + anchor(m.id) + '">' + (m.ab || m.sm ? "Abstract et détails" : "Détails") + " (semaine " + esc(m.w.replace("-W", ", n° ")) + ")</a>");
    var tags = m.pa.map(function (p) {
      var L = labels[p] || { l: p };
      return "<li" + (L.r ? ' class="rare"' : "") + ">" + esc(L.l) + "</li>";
    }).join("");
    var meta = m.s === "pubmed"
      ? '<p class="meta">' + (authors ? esc(authors.replace(/\.$/, "")) + ". " : "") + '<span class="j">' + esc(m.j) + "</span>" + (m.y ? ", " + m.y : "") + ".</p>"
      : m.s === "clinicaltrials" ? '<p class="meta">Statut : ' + esc(m.st || "non précisé") + "</p>"
      : '<p class="meta">' + esc(m.sn || "") + "</p>";
    return '<li class="item" id="' + anchor(m.id) + '" style="--ev: var(--ev-' + esc(m.e) + ')">' +
      '<div class="item-head"><div><span class="ev-label">' + esc(m.el) + "</span>" +
      (m.r ? ' <span class="retracted">Article rétracté</span>' : "") + "</div>" +
      '<button class="fav" type="button" aria-pressed="false" data-fav="' + esc(m.id) + '">☆</button></div>' +
      '<h3><a href="' + esc(m.u) + '" rel="noopener">' + esc(m.t) + "</a></h3>" + meta +
      '<div class="ids">' + ids.join("") + "</div>" +
      (tags ? '<ul class="tags">' + tags + "</ul>" : "") +
      '<p class="dates">Publication : ' + fmtDate(m.d) + ". Dernière vérification : " + fmtDate(m.lv) + (m.vm ? " (" + esc(m.vm) + ")" : "") + ".</p></li>";
  }

  function readFilters(form) {
    if (!form) return {};
    var fd = new FormData(form);
    return { q: (fd.get("q") || "").toString().toLowerCase().trim(), patho: fd.get("patho") || "", evidence: fd.get("evidence") || "",
      journal: fd.get("journal") || "", days: Number(fd.get("days") || 0) };
  }
  function matches(m, f) {
    if (f.patho && m.pa.indexOf(f.patho) < 0) return false;
    if (f.evidence && m.e !== f.evidence) return false;
    if (f.journal && m.j !== f.journal) return false;
    if (f.days) {
      if (!m.d) return false;
      var lim = new Date(Date.now() - f.days * 86400000).toISOString().slice(0, 10);
      if (m.d.length === 10 ? m.d < lim : m.d < lim.slice(0, m.d.length)) return false;
    }
    if (f.q && (m.t + " " + m.a.join(" ") + " " + m.j).toLowerCase().indexOf(f.q) < 0) return false;
    return true;
  }

  function setupList(ul, data) {
    var form = document.querySelector('[data-filter-for="' + ul.id + '"]');
    var more = document.querySelector('[data-more="' + ul.id + '"]');
    var countEl = form && form.querySelector(".count");
    var shown = PAGE;
    var current = [];
    var L = { mode: ul.dataset.mode, render: render };
    var base = data.filter(function (m) { return !ul.dataset.source || m.s === ul.dataset.source; })
      .sort(function (a, b) { return (b.d || "").localeCompare(a.d || ""); });

    function render(keepPage) {
      if (!keepPage) shown = PAGE;
      var f = readFilters(form);
      current = base.filter(function (m) { return (L.mode !== "favorites" || favs.has(m.id)) && matches(m, f); });
      if (!current.length) {
        ul.innerHTML = '<li class="empty">' + (L.mode === "favorites" && !favs.size
          ? "Aucun favori. Cliquez sur l'étoile d'un item pour l'ajouter."
          : base.length ? "Aucun item ne correspond aux filtres." : "Aucune publication pour l'instant : la liste se remplira à la première mise à jour automatique.") + "</li>";
      } else {
        ul.innerHTML = current.slice(0, shown).map(cardHtml).join("");
        paintAllStars(ul);
      }
      if (countEl) countEl.textContent = current.length + " item" + (current.length > 1 ? "s" : "");
      if (more) more.hidden = current.length <= shown;
    }
    if (form) {
      var params = new URLSearchParams(location.search);
      ["patho", "evidence", "journal", "days", "q"].forEach(function (k) {
        if (params.get(k) && form.elements[k]) form.elements[k].value = params.get(k);
      });
      form.addEventListener("input", function () { render(false); });
      form.addEventListener("change", function () { render(false); });
      form.querySelectorAll("[data-export]").forEach(function (b) {
        b.addEventListener("click", function () { exportList(b.dataset.export, current.map(citeFromMin)); });
      });
    }
    if (more) more.addEventListener("click", function () { shown += PAGE; render(true); });
    lists.push(L);
    render(false);
  }

  var clientLists = document.querySelectorAll("[data-client-list]");
  if (clientLists.length) {
    fetch("/items-min.json").then(function (r) { return r.json(); }).then(function (data) {
      clientLists.forEach(function (ul) { setupList(ul, data); });
    }).catch(function () {
      clientLists.forEach(function (ul) { ul.innerHTML = '<li class="empty">Impossible de charger la liste des items.</li>'; });
    });
  }

  /* ---- Export depuis une liste statique (pages thématiques, archives) ------------ */
  window.veilleExportStatic = function (kind, scope) {
    var cites = Array.prototype.map.call((scope || document).querySelectorAll("[data-cite]"), function (li) {
      return JSON.parse(li.dataset.cite);
    });
    exportList(kind, cites);
  };
  document.querySelectorAll("[data-export-static]").forEach(function (b) {
    b.addEventListener("click", function () { window.veilleExportStatic(b.dataset.exportStatic, document.getElementById("contenu")); });
  });
})();
