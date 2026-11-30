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
const source = document.querySelector("#job-source");
const role = document.querySelector("#job-role");
const location = document.querySelector("#job-location");
const career = document.querySelector("#job-career");
const count = document.querySelector("#job-count");
const empty = document.querySelector("#jobs-empty");
const jobs = Array.from(document.querySelectorAll(".quant-job"), (row) => {
  const { employer, group, category, location, title, careerStage } =
    row.dataset;
  const text = [title, employer, category, location].join(" ").toLowerCase();
  return {
    row,
    employer,
    group,
    category,
    cities: location.split(", "),
    text,
    careerStage,
  };
});

function filterJobs() {
  const words = search.value.toLowerCase().trim().split(/\s+/);
  const chosenSource = source.value;
  let visible = 0;
  for (const {
    row,
    employer,
    group,
    category,
    cities,
    text,
    careerStage,
  } of jobs) {
    const matches =
      (!chosenSource || chosenSource === group || chosenSource === employer) &&
      (!role.value || role.value === category) &&
      (!location.value || cities.includes(location.value)) &&
      (!career.value || career.value === careerStage) &&
      words.every((word) => text.includes(word));
    row.hidden = !matches;
    visible += Number(matches);
  }
  count.textContent = `${visible} of ${jobs.length} listed`;
  empty.hidden = visible > 0;
}

const jobFilters = Object.entries({
  q: search,
  source,
  role,
  location,
  career,
});
for (const [name, control] of jobFilters) {
  const value = url.searchParams.get(name) ?? "";
  if (
    control === search ||
    Array.from(control.options).some((option) => option.value === value)
  ) {
    control.value = value;
  }
  control.addEventListener(control === search ? "input" : "change", () => {
    filterJobs();
    updateParameter(name, control.value.trim());
  });
}
filterJobs();
document.querySelector(".quant-filters").hidden = false;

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
  for (const [name, control] of jobFilters) {
    setParameter(link.searchParams, name, control.value.trim());
  }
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
      copy.textContent = "Copy link";
      copyStatus.textContent = "";
    }, 2000);
  } catch {
    copy.textContent = "Copy link";
    shareInput.value = link.href;
    shareFallback.hidden = false;
    shareInput.focus();
    shareInput.select();
    copyStatus.textContent = "Share link selected. Copy it to share.";
  }
});
document.querySelector(".quant-toolbar").hidden = false;

const staleBefore = Date.now() - 36 * 60 * 60 * 1000;
for (const cell of document.querySelectorAll('[data-status="Current"]')) {
  if (Date.parse(cell.dataset.checked) < staleBefore) {
    cell.dataset.status = "Stale";
    cell.textContent = "Stale";
  }
}
