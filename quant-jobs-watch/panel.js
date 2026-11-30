const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
const panels = tabs.map((tab) =>
  document.getElementById(tab.getAttribute("aria-controls")),
);

function selectTab(selected) {
  tabs.forEach((tab, index) => {
    const active = tab === selected;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    panels[index].hidden = !active;
  });
}

for (const tab of tabs) {
  tab.addEventListener("click", () => selectTab(tab));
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
      selectTab(next);
      next.focus();
    }
  });
}
selectTab(tabs[0]);
document.querySelector(".quant-tabs").hidden = false;

const search = document.querySelector("#job-search");
const source = document.querySelector("#job-source");
const role = document.querySelector("#job-role");
const location = document.querySelector("#job-location");
const count = document.querySelector("#job-count");
const empty = document.querySelector("#jobs-empty");
const jobs = Array.from(document.querySelectorAll(".quant-job"), (row) => {
  const { employer, group, category, location, title } = row.dataset;
  const text = [title, employer, category, location].join(" ").toLowerCase();
  return { row, employer, group, category, cities: location.split(", "), text };
});

function filterJobs() {
  const words = search.value.toLowerCase().trim().split(/\s+/);
  const chosenSource = source.value;
  let visible = 0;
  for (const { row, employer, group, category, cities, text } of jobs) {
    const matches =
      (!chosenSource || chosenSource === group || chosenSource === employer) &&
      (!role.value || role.value === category) &&
      (!location.value || cities.includes(location.value)) &&
      words.every((word) => text.includes(word));
    row.hidden = !matches;
    visible += Number(matches);
  }
  count.textContent = `${visible} of ${jobs.length} listed`;
  empty.hidden = visible > 0;
}

for (const control of [search, source, role, location]) {
  control.addEventListener("input", filterJobs);
}
filterJobs();
document.querySelector(".quant-filters").hidden = false;

const graphFilter = document.querySelector(".quant-graph-filter");
const charts = document.querySelectorAll("[data-graph-group]");
graphFilter.addEventListener("change", (event) => {
  for (const chart of charts) {
    chart.hidden = chart.dataset.graphGroup !== event.target.value;
  }
});
graphFilter.hidden = false;

const staleBefore = Date.now() - 36 * 60 * 60 * 1000;
for (const cell of document.querySelectorAll('[data-status="Current"]')) {
  if (Date.parse(cell.dataset.checked) < staleBefore) {
    cell.dataset.status = "Stale";
    cell.textContent = "Stale";
  }
}
