const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
const panels = tabs.map((tab) =>
  document.getElementById(tab.getAttribute("aria-controls")),
);
const url = new URL(window.location.href);

function selectTab(selected) {
  tabs.forEach((tab, index) => {
    const active = tab === selected;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    panels[index].hidden = !active;
  });
}

function setParameter(parameters, name, value) {
  if (value) {
    parameters.set(name, value);
  } else {
    parameters.delete(name);
  }
}

function updateParameter(name, value) {
  setParameter(url.searchParams, name, value);
  if (url.href !== window.location.href) {
    window.history.replaceState(null, "", url);
  }
}

function openTab(tab) {
  selectTab(tab);
  const panel = tab.getAttribute("aria-controls");
  updateParameter("tab", panel === "jobs" ? "" : panel);
}

for (const tab of tabs) {
  tab.addEventListener("click", () => openTab(tab));
  tab.addEventListener("keydown", (event) => {
    const index = tabs.indexOf(tab);
    const next = {
      ArrowLeft: tabs[(index - 1 + tabs.length) % tabs.length],
      ArrowRight: tabs[(index + 1) % tabs.length],
      Home: tabs[0],
      End: tabs.at(-1),
    }[event.key];
    if (next) {
      event.preventDefault();
      openTab(next);
      next.focus();
    }
  });
}
const tabParam = url.searchParams.get("tab");
const sharedTab = tabParam === "graphs" ? "stats" : tabParam;
selectTab(
  tabs.find((tab) => tab.getAttribute("aria-controls") === sharedTab) ??
    tabs[0],
);

const search = document.querySelector("#job-search");
const count = document.querySelector("#job-count");
const empty = document.querySelector("#jobs-empty");
const clearFilters = document.querySelector("#clear-filters");
const list = document.querySelector(".quant-jobs");
const filterBar = document.querySelector(".quant-filter-bar");
const filtersToggle = document.querySelector("#filters-toggle");
const chips = document.querySelector(".quant-chips");
const tools = document.querySelector(".quant-results-tools");
const newOnly = document.querySelector("#job-new");
const newCount = document.querySelector("#job-new-count");
const newAvailable = !newOnly.closest("label").hidden;
const sortSelect = document.querySelector("#job-sort");
const jobs = Array.from(
  document.querySelectorAll(".quant-job"),
  (row, index) => {
    const { employer, category, location, title, careerStage, date } =
      row.dataset;
    const text = [title, employer, category, location].join(" ").toLowerCase();
    return {
      row,
      index,
      title,
      employer,
      date,
      text,
      isNew: row.dataset.new === "true",
      titleElement: row.querySelector(".quant-title"),
      // Every value a job answers to, per filter dimension.
      values: {
        source: [employer],
        role: [category],
        location: location.split(", "),
        career: [careerStage],
      },
    };
  },
);

// Each <select> becomes a dropdown of checkboxes; ticking several values of one
// dimension matches jobs with any of them.
function multiFilter(name, select) {
  const [all, ...rest] = Array.from(select.options);
  const label = document.querySelector(`label[for="${select.id}"]`);
  const details = document.createElement("details");
  const summary = document.createElement("summary");
  const menu = document.createElement("div");
  details.className = "quant-multi";
  summary.id = select.id;
  label.id = `${select.id}-label`;
  summary.setAttribute("aria-labelledby", `${label.id} ${summary.id}`);
  menu.className = "quant-multi-menu";
  const boxes = rest.map((option) => {
    const item = document.createElement("label");
    const box = document.createElement("input");
    const text = document.createElement("span");
    const number = document.createElement("span");
    box.type = "checkbox";
    box.value = option.value;
    number.className = "quant-multi-count";
    text.textContent = option.textContent;
    item.append(box, text, number);
    menu.append(item);
    return { box, number, item, text: option.textContent };
  });
  let find = null;
  if (boxes.length > 8) {
    find = document.createElement("input");
    find.type = "search";
    find.className = "quant-multi-find";
    find.placeholder = "Type to narrow…";
    find.setAttribute("aria-label", `Find ${label.textContent.toLowerCase()}`);
    find.addEventListener("input", () => {
      const query = find.value.toLowerCase().trim();
      for (const { item, text } of boxes) {
        item.hidden = Boolean(query) && !text.toLowerCase().includes(query);
      }
    });
    menu.prepend(find);
  }
  details.addEventListener("toggle", () => {
    if (details.open && find) find.focus();
  });
  details.append(summary, menu);
  select.replaceWith(details);
  label.removeAttribute("for");
  const filter = {
    name,
    label: label.textContent,
    details,
    boxes,
    get chosen() {
      return boxes.filter(({ box }) => box.checked).map(({ box }) => box.value);
    },
    set(values) {
      for (const { box } of boxes) {
        box.checked = values.includes(box.value);
      }
    },
    textOf(value) {
      return boxes.find(({ box }) => box.value === value)?.text ?? value;
    },
    renderSummary() {
      const shown = this.chosen.map((value) => this.textOf(value));
      summary.textContent =
        shown.length === 0
          ? all.textContent
          : shown.length < 3
            ? shown.join(", ")
            : `${shown.length} selected`;
    },
  };
  filter.renderSummary();
  return filter;
}

const filters = [
  multiFilter("source", document.querySelector("#job-source")),
  multiFilter("role", document.querySelector("#job-role")),
  multiFilter("location", document.querySelector("#job-location")),
  multiFilter("career", document.querySelector("#job-career")),
];

function searchWords() {
  return search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
}

// `skip` leaves one filter (or "new") out, to count what ticking it would add.
function passes(job, skip) {
  const words = searchWords();
  return (
    words.every((word) => job.text.includes(word)) &&
    (skip === "new" || !newOnly.checked || job.isNew) &&
    filters.every((filter) => {
      const chosen = filter.chosen;
      return (
        filter === skip ||
        chosen.length === 0 ||
        job.values[filter.name].some((value) => chosen.includes(value))
      );
    })
  );
}

// Rebuild a title with <mark> around search matches, using text nodes only.
function highlight(element, title, words) {
  element.replaceChildren();
  const lower = title.toLowerCase();
  let index = 0;
  while (words.length) {
    let start = -1;
    let length = 0;
    for (const word of words) {
      const at = lower.indexOf(word, index);
      if (
        at !== -1 &&
        (start === -1 || at < start || (at === start && word.length > length))
      ) {
        start = at;
        length = word.length;
      }
    }
    if (start === -1) break;
    element.append(title.slice(index, start));
    const mark = document.createElement("mark");
    mark.textContent = title.slice(start, start + length);
    element.append(mark);
    index = start + length;
  }
  element.append(title.slice(index));
}

const sorters = {
  newest: (a, b) => b.date.localeCompare(a.date) || a.index - b.index,
  title: (a, b) =>
    a.title.localeCompare(b.title, undefined, { sensitivity: "base" }) ||
    a.index - b.index,
  employer: (a, b) =>
    a.employer.localeCompare(b.employer, undefined, { sensitivity: "base" }) ||
    a.index - b.index,
};

function sortJobs() {
  const order = sorters[sortSelect.value] ?? sorters.title;
  list.append(...jobs.toSorted(order).map((job) => job.row));
}

function chip(text, title, remove) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "quant-chip";
  button.textContent = text;
  button.title = title;
  button.setAttribute("aria-label", title);
  button.addEventListener("click", () => {
    remove();
    update();
  });
  return button;
}

function renderChips() {
  const items = [];
  const query = search.value.trim();
  if (query) {
    items.push(chip(`“${query}”`, "Clear search", () => (search.value = "")));
  }
  if (newOnly.checked) {
    items.push(
      chip(
        "New this week",
        "Show all listings",
        () => (newOnly.checked = false),
      ),
    );
  }
  for (const filter of filters) {
    for (const value of filter.chosen) {
      const text = filter.textOf(value);
      items.push(
        chip(text, `Remove ${filter.label.toLowerCase()} filter: ${text}`, () =>
          filter.set(filter.chosen.filter((other) => other !== value)),
        ),
      );
    }
  }
  if (items.length > 1) {
    const clear = chip("Clear all", "Clear all filters", () => {
      search.value = "";
      newOnly.checked = false;
      for (const filter of filters) filter.set([]);
    });
    clear.classList.add("quant-chip-clear");
    items.push(clear);
  }
  chips.replaceChildren(...items);
  chips.hidden = items.length === 0;
  const active = items.length - (items.length > 1 ? 1 : 0);
  filtersToggle.textContent = active ? `Filters (${active})` : "Filters";
}

function filterJobs() {
  const words = searchWords();
  let visible = 0;
  for (const job of jobs) {
    const matches = passes(job, null);
    job.row.hidden = !matches;
    visible += Number(matches);
    if (matches && job.titleElement) {
      highlight(job.titleElement, job.title, words);
    }
  }
  // Counts next to each option: listings that would match if it were ticked
  // alongside the choices made in the other dimensions.
  for (const filter of filters) {
    const pool = jobs.filter((job) => passes(job, filter));
    for (const { box, number, item } of filter.boxes) {
      const total = pool.filter((job) =>
        job.values[filter.name].includes(box.value),
      ).length;
      number.textContent = total;
      item.dataset.empty = String(total === 0);
    }
    filter.renderSummary();
  }
  newCount.textContent = `(${jobs.filter((job) => job.isNew && passes(job, "new")).length})`;
  count.textContent = `${visible} of ${jobs.length} listed`;
  empty.hidden = visible > 0;
  clearFilters.hidden = jobs.length === 0;
}

// Write the current filters, toggle and sort order into URL parameters.
function writeFilters(parameters) {
  setParameter(parameters, "q", search.value.trim());
  for (const filter of filters) {
    parameters.delete(filter.name);
    for (const value of filter.chosen) {
      parameters.append(filter.name, value);
    }
  }
  setParameter(parameters, "new", newOnly.checked ? "1" : "");
  setParameter(
    parameters,
    "sort",
    sortSelect.value === "title" ? "" : sortSelect.value,
  );
}

function saveFilters() {
  const saved = new URLSearchParams();
  writeFilters(saved);
  try {
    localStorage.setItem(SAVED_KEY, saved.toString());
  } catch {
    // Storage can be blocked; the URL still carries the filters.
  }
}

function update() {
  filterJobs();
  renderChips();
  writeFilters(url.searchParams);
  saveFilters();
  if (url.href !== window.location.href) {
    window.history.replaceState(null, "", url);
  }
}

// A bare link restores the last filters used in this browser.
const filterKeys = [
  "q",
  "new",
  "sort",
  ...filters.map((filter) => filter.name),
];
const SAVED_KEY = "quant-jobs-filters";
if (!filterKeys.some((key) => url.searchParams.has(key))) {
  try {
    const saved = new URLSearchParams(localStorage.getItem(SAVED_KEY) ?? "");
    for (const [key, value] of saved) {
      if (filterKeys.includes(key)) url.searchParams.append(key, value);
    }
  } catch {
    // Storage can be blocked; start with no filters.
  }
}
search.value = url.searchParams.get("q") ?? "";
newOnly.checked = newAvailable && url.searchParams.get("new") === "1";
const sharedSort = url.searchParams.get("sort");
if (sharedSort in sorters) sortSelect.value = sharedSort;
for (const filter of filters) {
  filter.set(url.searchParams.getAll(filter.name));
  filter.details.addEventListener("change", (event) => {
    if (event.target.type === "checkbox") update();
  });
}
search.addEventListener("input", update);
clearFilters.addEventListener("click", () => {
  search.value = "";
  newOnly.checked = false;
  for (const filter of filters) filter.set([]);
  update();
});
newOnly.addEventListener("change", update);
sortSelect.addEventListener("change", () => {
  sortJobs();
  update();
});
document.addEventListener("click", (event) => {
  for (const { details } of filters) {
    if (!details.contains(event.target)) details.open = false;
  }
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  for (const { details } of filters) {
    if (details.open) {
      details.open = false;
      details.querySelector("summary").focus();
    }
  }
});
filtersToggle.addEventListener("click", () => {
  const open = filtersToggle.getAttribute("aria-expanded") !== "true";
  filtersToggle.setAttribute("aria-expanded", String(open));
  filterBar.toggleAttribute("data-open", open);
});

// Mark the filter bar while it is stuck to the top of the viewport.
const sentinel = document.createElement("div");
filterBar.before(sentinel);
new IntersectionObserver(([entry]) => {
  filterBar.toggleAttribute("data-stuck", !entry.isIntersecting);
}).observe(sentinel);

sortJobs();
update();
filtersToggle.hidden = false;
filterBar.hidden = false;
tools.hidden = false;

const graphFilter = document.querySelector(".quant-graph-filter");
const charts = document.querySelectorAll("[data-graph-group]");
function filterCharts(group) {
  for (const chart of charts) {
    chart.hidden = chart.dataset.graphGroup !== group;
  }
}
const graphGroup = Array.from(graphFilter.querySelectorAll("input")).find(
  (radio) => radio.value === url.searchParams.get("graph-source"),
);
if (graphGroup) {
  graphGroup.checked = true;
  filterCharts(graphGroup.value);
}
graphFilter.addEventListener("change", (event) => {
  filterCharts(event.target.value);
  updateParameter("graph-source", event.target.value);
});
graphFilter.hidden = false;

const copy = document.querySelector("#copy-link");
const shareFallback = document.querySelector("#share-fallback");
const shareInput = document.querySelector("#share-url");
const copyStatus = document.querySelector("#copy-status");
let copyTimer;
copy.addEventListener("click", async () => {
  const link = new URL(window.location.href);
  writeFilters(link.searchParams);
  const tab = tabs.find(
    (item) => item.getAttribute("aria-selected") === "true",
  );
  const panel = tab.getAttribute("aria-controls");
  setParameter(link.searchParams, "tab", panel === "jobs" ? "" : panel);
  setParameter(
    link.searchParams,
    "graph-source",
    graphFilter.querySelector("input:checked").value,
  );
  window.clearTimeout(copyTimer);
  try {
    await navigator.clipboard.writeText(link.href);
    shareFallback.hidden = true;
    copy.textContent = "Copied";
    copyStatus.textContent = "Link copied.";
    copyTimer = window.setTimeout(() => {
      copy.textContent = "Copy filter link";
      copyStatus.textContent = "";
    }, 2000);
  } catch {
    copy.textContent = "Copy filter link";
    shareInput.value = link.href;
    shareFallback.hidden = false;
    shareInput.focus();
    shareInput.select();
    copyStatus.textContent = "Share link selected. Copy it to share.";
  }
});
document.querySelector(".quant-toolbar").hidden = false;

const staleBefore = Date.now() - 36 * 60 * 60 * 1000;
let staleChanged = false;
for (const cell of document.querySelectorAll('[data-status="Current"]')) {
  if (Date.parse(cell.dataset.checked) < staleBefore) {
    cell.dataset.status = "Stale";
    cell.textContent = "Stale";
    staleChanged = true;
  }
}
// Keep problems first, then the sources with the most positions.
if (staleChanged) {
  const severity = { Unavailable: 0, Stale: 1, Current: 2 };
  const body = document.querySelector("#fetch-status .quant-sources tbody");
  const key = (row) => [
    severity[row.querySelector("[data-status]").dataset.status],
    // "—" (never fetched) sorts after zero.
    -(Number.parseInt(row.cells[1].textContent, 10) + 1 || 0),
    row.cells[0].textContent.toLowerCase(),
  ];
  body.append(
    ...Array.from(body.rows).sort((a, b) => {
      const [x, y] = [key(a), key(b)];
      return x[0] - y[0] || x[1] - y[1] || x[2].localeCompare(y[2]);
    }),
  );
}

const themeToggle = document.querySelector("#theme-toggle");
function showTheme() {
  const dark = document.documentElement.dataset.theme === "dark";
  themeToggle.setAttribute("aria-pressed", String(dark));
  themeToggle.title = dark ? "Switch to light mode" : "Switch to dark mode";
}
themeToggle.addEventListener("click", () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  try {
    // Quarto's key: "alternate" is the dark theme on bwrob.dev.
    localStorage.setItem("quarto-color-scheme", dark ? "alternate" : "default");
  } catch {
    // Storage blocked: the choice lasts for this page view only.
  }
  showTheme();
});
showTheme();
themeToggle.hidden = false;

// Trend charts: a crosshair (line) or highlighted column follows the pointer
// or the arrow keys, with the value and date in one tooltip.
for (const plot of document.querySelectorAll(".quant-plot")) {
  const dates = JSON.parse(plot.dataset.dates);
  const values = JSON.parse(plot.dataset.values);
  const cross = plot.querySelector(".quant-cross");
  const tip = plot.querySelector(".quant-tip");
  const bars = Array.from(plot.querySelectorAll(".quant-bars span"));
  const columns = plot.dataset.kind === "columns";
  const last = values.length - 1;
  let current = last;
  const xOf = (index) =>
    columns ? (index + 0.5) / values.length : last ? index / last : 0.5;
  function show(index) {
    current = Math.max(0, Math.min(last, index));
    const x = xOf(current) * 100;
    cross.style.left = `${x}%`;
    tip.style.left = `clamp(4rem, ${x}%, calc(100% - 4rem))`;
    const strong = document.createElement("strong");
    strong.textContent = values[current] ?? "no snapshot";
    tip.replaceChildren(strong, ` · ${dates[current]}`);
    bars.forEach((bar, i) => bar.toggleAttribute("data-active", i === current));
    cross.hidden = columns;
    tip.hidden = false;
  }
  function hide() {
    cross.hidden = true;
    tip.hidden = true;
    for (const bar of bars) bar.removeAttribute("data-active");
  }
  plot.addEventListener("pointermove", (event) => {
    const box = plot.getBoundingClientRect();
    const fraction = (event.clientX - box.left) / box.width;
    show(
      columns
        ? Math.floor(fraction * values.length)
        : Math.round(fraction * last),
    );
  });
  plot.addEventListener("pointerleave", hide);
  plot.addEventListener("focus", () => show(current));
  plot.addEventListener("blur", hide);
  plot.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (step) {
      event.preventDefault();
      show(current + step);
    }
  });
}
