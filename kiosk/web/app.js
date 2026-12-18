(() => {
  const WATERMARKS = {
    pioneers: `<svg viewBox="0 0 200 200" fill="currentColor"><path d="M92 18h16l5 22a62 62 0 0 1 18 7l15-17 12 10-10 20a62 62 0 0 1 12 14l22-5 6 15-20 11a62 62 0 0 1 0 20l20 11-6 15-22-5a62 62 0 0 1-12 14l10 20-12 10-15-17a62 62 0 0 1-18 7l-5 22H92l-5-22a62 62 0 0 1-18-7l-15 17-12-10 10-20a62 62 0 0 1-12-14l-22 5-6-15 20-11a62 62 0 0 1 0-20L12 84l6-15 22 5a62 62 0 0 1 12-14L42 40l12-10 15 17a62 62 0 0 1 18-7l5-22zm8 52a30 30 0 1 0 0 60 30 30 0 0 0 0-60z"/></svg>`,
    "pocket-power": `<svg viewBox="0 0 200 200" fill="currentColor"><rect x="48" y="20" width="104" height="160" rx="14" fill="none" stroke="currentColor" stroke-width="10"/><rect x="66" y="38" width="68" height="32" rx="4"/><circle cx="76" cy="96" r="9"/><circle cx="100" cy="96" r="9"/><circle cx="124" cy="96" r="9"/><circle cx="76" cy="126" r="9"/><circle cx="100" cy="126" r="9"/><circle cx="124" cy="126" r="9"/><circle cx="76" cy="156" r="9"/><circle cx="100" cy="156" r="9"/><circle cx="124" cy="156" r="9"/></svg>`,
    default: `<svg viewBox="0 0 200 200" fill="none" stroke="currentColor" stroke-width="8"><rect x="50" y="50" width="100" height="100" rx="10"/><path d="M80 20v30M100 20v30M120 20v30M80 150v30M100 150v30M120 150v30M20 80h30M20 100h30M20 120h30M150 80h30M150 100h30M150 120h30"/></svg>`,
  };

  const state = {
    config: null,
    collections: null,
    activeTab: "themes",
    attractIndex: 0,
    attractTimer: null,
    currentCollection: null,
    collectionMode: "highlights",
    exhibits: [],
    slideIndex: 0,
    availableEras: [],
    availableMakers: [],
    eraFilter: null,
    makerFilter: null,
    largeText: false,
    idleTimeoutMs: 75000,
    idleWarningHandle: null,
    idleCountdownHandle: null,
    currentScreen: "attract",
  };

  const el = (id) => document.getElementById(id);

  async function apiGet(url) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  function recordEvent(event, key = null) {
    fetch("/api/analytics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event, key }),
    }).catch(() => {});
  }

  function setScreen(name) {
    state.currentScreen = name;
    el("app").dataset.screen = name;
    ["attract", "topics", "slide", "grid"].forEach((s) => {
      const node = el(`screen-${s}`);
      const active = s === name;
      node.hidden = !active;
      node.classList.toggle("screen--active", active);
      if (active) node.scrollTop = 0;
    });

    el("nav-pager").hidden = name !== "slide";
    if (name !== "slide") {
      el("watermark-layer").innerHTML = WATERMARKS.default;
    }
    resetIdleTimer();
  }

  function renderMetaList(targetEl, item) {
    targetEl.innerHTML = "";
    const rows = [];
    if (item.date) rows.push(["Date", item.date]);
    if (item.makers && item.makers.length) rows.push(["Maker", item.makers.join("; ")]);
    if (item.places && item.places.length) rows.push(["Place", item.places.join("; ")]);
    if (item.materials && item.materials.length) rows.push(["Materials", item.materials.join(", ")]);

    rows.forEach(([label, val]) => {
      const dt = document.createElement("dt");
      dt.textContent = label;
      const dd = document.createElement("dd");
      dd.textContent = val;
      targetEl.appendChild(dt);
      targetEl.appendChild(dd);
    });
  }

  function renderAttractSlide() {
    const slides = state.config?.attract_slides || [];
    if (!slides.length) return;
    const item = slides[state.attractIndex % slides.length];
    el("attract-title").textContent = item.title;
    el("attract-desc").textContent = item.short_description;
    el("attract-image").src = item.image_endpoint;
    el("attract-image").alt = item.title;
    el("attract-caption-1").textContent = item.caption_line_1;
    el("attract-caption-2").textContent = item.caption_line_2;
  }

  function startAttractRotation() {
    if (state.attractTimer) clearInterval(state.attractTimer);
    state.attractTimer = setInterval(() => {
      if (state.currentScreen === "attract" && el("lightbox").hidden) {
        state.attractIndex += 1;
        renderAttractSlide();
      }
    }, 6500);
  }

  function renderTopicsGrid() {
    const grid = el("topics-grid");
    grid.innerHTML = "";
    const items = state.collections?.[state.activeTab] || [];

    items.forEach((col) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "topic-card";
      card.addEventListener("click", () => openCollection(col.kind, col.key));

      if (col.preview_endpoint) {
        const img = document.createElement("img");
        img.className = "topic-card-img";
        img.src = col.preview_endpoint;
        img.alt = col.label;
        img.loading = "lazy";
        card.appendChild(img);
      }

      const body = document.createElement("div");
      body.className = "topic-card-body";

      const top = document.createElement("div");
      top.className = "topic-card-top";
      const title = document.createElement("span");
      title.className = "topic-card-title";
      title.textContent = col.label;
      const count = document.createElement("span");
      count.className = "topic-card-count";
      count.textContent = `${col.count}`;
      top.appendChild(title);
      top.appendChild(count);
      body.appendChild(top);

      if (col.subtitle) {
        const sub = document.createElement("p");
        sub.className = "topic-card-sub";
        sub.textContent = col.subtitle;
        body.appendChild(sub);
      }

      card.appendChild(body);
      grid.appendChild(card);
    });
  }

  async function openCollection(kind, key, options = {}) {
    const mode = options.mode || (kind === "theme" ? "highlights" : "all");
    state.collectionMode = mode;
    state.eraFilter = options.era || null;
    state.makerFilter = options.maker || null;

    await loadCollectionData(kind, key);
    recordEvent("collection_opened", `${kind}:${key}`);

    if (options.view === "grid" || (!options.view && kind !== "theme" && state.exhibits.length > 15)) {
      renderGridView();
      setScreen("grid");
    } else {
      state.slideIndex = 0;
      renderSlideView();
      setScreen("slide");
    }
  }

  async function loadCollectionData(kind, key) {
    const params = new URLSearchParams({
      kind,
      key,
      mode: state.collectionMode,
    });
    if (state.eraFilter) params.set("era", state.eraFilter);
    if (state.makerFilter) params.set("maker", state.makerFilter);

    const data = await apiGet(`/api/collection?${params.toString()}`);
    state.currentCollection = data.collection;
    state.exhibits = data.exhibits;
    state.availableEras = data.available_eras;
    state.availableMakers = data.available_makers;
  }

  function renderSlideView() {
    const col = state.currentCollection;
    el("slide-collection-name").textContent = col ? col.label : "Collection";
    el("watermark-layer").innerHTML = WATERMARKS[col?.key] || WATERMARKS.default;

    const totalInCollection = col?.total_in_collection ?? state.exhibits.length;
    const toggleBtn = el("btn-toggle-highlights");
    if (totalInCollection > state.exhibits.length && state.collectionMode === "highlights") {
      toggleBtn.hidden = false;
      toggleBtn.textContent = `Showing ${state.exhibits.length} Highlights · View All ${totalInCollection}`;
    } else {
      toggleBtn.hidden = true;
    }
    el("btn-open-grid").textContent = `View All in Grid (${totalInCollection})`;

    if (!state.exhibits.length) {
      renderGridView();
      setScreen("grid");
      return;
    }

    if (state.slideIndex >= state.exhibits.length) state.slideIndex = 0;
    const item = state.exhibits[state.slideIndex];

    el("slide-title").textContent = item.title;
    el("slide-description").textContent = item.short_description;
    el("btn-read-more").hidden = !item.has_long_description;
    renderMetaList(el("slide-meta"), item);

    el("slide-image").src = item.image_endpoint;
    el("slide-image").alt = item.title;
    el("slide-caption-1").textContent = item.caption_line_1;
    el("slide-caption-2").textContent = item.caption_line_2;

    renderPager();
    recordEvent("exhibit_viewed", item.uid);
  }

  function renderPager() {
    const total = state.exhibits.length;
    const idx = state.slideIndex;
    const atStart = idx <= 0;
    const atEnd = idx >= total - 1;

    el("nav-prev").disabled = atStart;
    el("nav-next").disabled = atEnd;
    el("btn-inline-next").disabled = atEnd;

    const dotsContainer = el("nav-dots");
    dotsContainer.innerHTML = "";
    if (total <= 10) {
      for (let i = 0; i < total; i += 1) {
        const dot = document.createElement("button");
        dot.type = "button";
        dot.className = `pager-dot${i === idx ? " pager-dot--active" : ""}`;
        dot.setAttribute("aria-label", `Go to exhibit ${i + 1} of ${total}`);
        dot.addEventListener("click", () => {
          state.slideIndex = i;
          renderSlideView();
        });
        dotsContainer.appendChild(dot);
      }
    } else {
      const counter = document.createElement("span");
      counter.textContent = `${idx + 1} / ${total}`;
      dotsContainer.appendChild(counter);
    }
  }

  function renderFilterChips() {
    const eraRow = el("filter-eras");
    const makerRow = el("filter-makers");
    eraRow.innerHTML = "";
    makerRow.innerHTML = "";

    if (state.availableEras.length > 1) {
      const allEra = document.createElement("button");
      allEra.type = "button";
      allEra.className = `pill-btn${!state.eraFilter ? " pill-btn--active" : ""}`;
      allEra.textContent = "All Eras";
      allEra.addEventListener("click", () => applyGridFilter(null, state.makerFilter));
      eraRow.appendChild(allEra);

      state.availableEras.forEach((era) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `pill-btn${state.eraFilter === era.key ? " pill-btn--active" : ""}`;
        btn.textContent = `${era.label} (${era.count})`;
        btn.addEventListener("click", () => applyGridFilter(era.key, state.makerFilter));
        eraRow.appendChild(btn);
      });
    }

    if (state.availableMakers.length > 1) {
      const allMaker = document.createElement("button");
      allMaker.type = "button";
      allMaker.className = `pill-btn${!state.makerFilter ? " pill-btn--active" : ""}`;
      allMaker.textContent = "All Makers";
      allMaker.addEventListener("click", () => applyGridFilter(state.eraFilter, null));
      makerRow.appendChild(allMaker);

      state.availableMakers.slice(0, 8).forEach((maker) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `pill-btn${state.makerFilter === maker.key ? " pill-btn--active" : ""}`;
        btn.textContent = `${maker.label} (${maker.count})`;
        btn.addEventListener("click", () => applyGridFilter(state.eraFilter, maker.key));
        makerRow.appendChild(btn);
      });
    }
  }

  async function applyGridFilter(eraKey, makerKey) {
    if (!state.currentCollection) return;
    state.collectionMode = "all";
    state.eraFilter = eraKey;
    state.makerFilter = makerKey;
    await loadCollectionData(state.currentCollection.kind, state.currentCollection.key);
    renderGridView();
  }

  function renderGridView() {
    const col = state.currentCollection;
    el("grid-collection-label").textContent = col ? col.label : "Collection";
    el("grid-count-heading").textContent = `${state.exhibits.length} Exhibit${state.exhibits.length === 1 ? "" : "s"}`;
    renderFilterChips();

    const grid = el("exhibit-grid");
    const empty = el("grid-empty");
    grid.innerHTML = "";

    if (!state.exhibits.length) {
      empty.hidden = false;
      el("btn-back-to-slide").hidden = true;
      return;
    }

    empty.hidden = true;
    el("btn-back-to-slide").hidden = false;

    state.exhibits.forEach((item, index) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "exhibit-card";
      card.addEventListener("click", () => {
        state.slideIndex = index;
        renderSlideView();
        setScreen("slide");
      });

      const img = document.createElement("img");
      img.src = item.image_endpoint;
      img.alt = item.title;
      img.loading = "lazy";
      card.appendChild(img);

      const body = document.createElement("div");
      body.className = "exhibit-card-body";
      const title = document.createElement("p");
      title.className = "exhibit-card-title";
      title.textContent = item.title;
      body.appendChild(title);

      const subParts = [item.date, item.maker_groups?.[0]].filter(Boolean);
      if (subParts.length) {
        const meta = document.createElement("p");
        meta.className = "exhibit-card-meta";
        meta.textContent = subParts.join(" · ");
        body.appendChild(meta);
      }

      card.appendChild(body);
      grid.appendChild(card);
    });
  }

  async function openLightbox(uid) {
    const detail = await apiGet(`/api/exhibit/${encodeURIComponent(uid)}`);
    showLightboxDetail(detail);
    recordEvent("touch_zoom", uid);
  }

  function showLightboxDetail(detail) {
    el("lightbox-era").textContent = detail.era_label;
    el("lightbox-title").textContent = detail.title;
    el("lightbox-description").textContent = detail.description;
    renderMetaList(el("lightbox-meta"), detail);

    el("lightbox-image").src = detail.image_endpoint;
    el("lightbox-image").alt = detail.title;
    el("lightbox-caption-1").textContent = detail.caption_line_1;
    el("lightbox-caption-2").textContent = detail.caption_line_2;
    el("lightbox-reference").textContent = `Collection ID: ${detail.uid} · Accession: ${detail.identifier}`;

    const rightsParts = [];
    if (detail.image_copyright) rightsParts.push(detail.image_copyright);
    if (detail.image_licence) rightsParts.push(`Licence: ${detail.image_licence}`);
    el("lightbox-rights").textContent = rightsParts.length
      ? rightsParts.join(" · ")
      : "Rights details available in Science Museum Group records.";

    el("lightbox").hidden = false;
  }

  function closeLightbox() {
    el("lightbox").hidden = true;
  }

  async function openSurprise() {
    const detail = await apiGet("/api/surprise");
    showLightboxDetail(detail);
  }

  function clearIdleTimers() {
    if (state.idleWarningHandle) clearTimeout(state.idleWarningHandle);
    if (state.idleCountdownHandle) clearInterval(state.idleCountdownHandle);
    el("idle-toast").hidden = true;
  }

  function resetIdleTimer() {
    clearIdleTimers();
    if (state.currentScreen === "attract" && el("lightbox").hidden) {
      return;
    }

    const warnAfter = Math.max(5000, state.idleTimeoutMs - 10000);
    state.idleWarningHandle = setTimeout(() => {
      let remaining = 10;
      el("idle-countdown").textContent = String(remaining);
      el("idle-toast").hidden = false;

      state.idleCountdownHandle = setInterval(() => {
        remaining -= 1;
        if (remaining <= 0) {
          performIdleReset();
        } else {
          el("idle-countdown").textContent = String(remaining);
        }
      }, 1000);
    }, warnAfter);
  }

  function performIdleReset() {
    clearIdleTimers();
    closeLightbox();
    state.eraFilter = null;
    state.makerFilter = null;
    state.largeText = false;
    document.body.classList.remove("large-text");
    el("nav-large-text").setAttribute("aria-pressed", "false");
    recordEvent("idle_reset");
    setScreen("attract");
  }

  function bindEvents() {
    el("btn-start-explore").addEventListener("click", () => setScreen("topics"));
    el("btn-attract-surprise").addEventListener("click", openSurprise);
    el("btn-hub-surprise").addEventListener("click", openSurprise);

    el("attract-frame-btn").addEventListener("click", () => {
      const slides = state.config?.attract_slides || [];
      const current = slides[state.attractIndex % Math.max(1, slides.length)];
      if (current) {
        openLightbox(current.uid);
      } else {
        setScreen("topics");
      }
    });

    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeTab = btn.dataset.tab;
        document.querySelectorAll(".tab-btn").forEach((b) => {
          const active = b === btn;
          b.classList.toggle("tab-btn--active", active);
          b.setAttribute("aria-selected", String(active));
        });
        renderTopicsGrid();
      });
    });

    el("nav-home").addEventListener("click", () => {
      closeLightbox();
      setScreen("attract");
    });

    el("nav-topics").addEventListener("click", () => {
      closeLightbox();
      setScreen("topics");
    });

    el("nav-prev").addEventListener("click", () => {
      if (state.slideIndex > 0) {
        state.slideIndex -= 1;
        renderSlideView();
      }
    });

    const stepNext = () => {
      if (state.slideIndex < state.exhibits.length - 1) {
        state.slideIndex += 1;
        renderSlideView();
      }
    };
    el("nav-next").addEventListener("click", stepNext);
    el("btn-inline-next").addEventListener("click", stepNext);

    el("btn-toggle-highlights").addEventListener("click", async () => {
      if (!state.currentCollection) return;
      state.collectionMode = "all";
      await loadCollectionData(state.currentCollection.kind, state.currentCollection.key);
      state.slideIndex = 0;
      renderSlideView();
    });

    el("btn-open-grid").addEventListener("click", async () => {
      if (!state.currentCollection) return;
      if (state.collectionMode !== "all") {
        state.collectionMode = "all";
        await loadCollectionData(state.currentCollection.kind, state.currentCollection.key);
      }
      renderGridView();
      setScreen("grid");
    });

    el("btn-back-to-slide").addEventListener("click", () => {
      state.slideIndex = 0;
      renderSlideView();
      setScreen("slide");
    });

    el("btn-reset-filters").addEventListener("click", () => applyGridFilter(null, null));
    el("btn-empty-topics").addEventListener("click", () => setScreen("topics"));

    el("btn-touch-media").addEventListener("click", () => {
      const current = state.exhibits[state.slideIndex];
      if (current) openLightbox(current.uid);
    });
    el("btn-read-more").addEventListener("click", () => {
      const current = state.exhibits[state.slideIndex];
      if (current) openLightbox(current.uid);
    });

    el("btn-lightbox-close").addEventListener("click", closeLightbox);
    el("lightbox").addEventListener("click", (evt) => {
      if (evt.target === el("lightbox")) closeLightbox();
    });

    el("nav-large-text").addEventListener("click", () => {
      state.largeText = !state.largeText;
      document.body.classList.toggle("large-text", state.largeText);
      el("nav-large-text").setAttribute("aria-pressed", String(state.largeText));
      recordEvent("large_text_toggle");
    });

    el("btn-stay-active").addEventListener("click", resetIdleTimer);

    ["pointerdown", "keydown", "scroll"].forEach((evtName) => {
      window.addEventListener(evtName, resetIdleTimer, { passive: true });
    });
  }

  async function init() {
    bindEvents();
    const [config, collections] = await Promise.all([
      apiGet("/api/config"),
      apiGet("/api/collections"),
    ]);
    state.config = config;
    state.collections = collections;
    state.idleTimeoutMs = (config.idle_timeout_seconds || 75) * 1000;
    el("total-count").textContent = Number(config.total_exhibits || 0).toLocaleString();

    renderAttractSlide();
    renderTopicsGrid();
    startAttractRotation();
  }

  init().catch((err) => {
    el("attract-title").textContent = "Unable to load kiosk data";
    el("attract-desc").textContent = String(err);
  });
})();
