const $ = (id) => document.getElementById(id);
const CONFIRM_MS = 6000;

const theme = $("theme");
theme.value = document.documentElement.dataset.theme || "system";
theme.addEventListener("change", () => {
  if (theme.value === "system") {
    delete document.documentElement.dataset.theme;
    localStorage.removeItem("theme");
  } else {
    document.documentElement.dataset.theme = theme.value;
    localStorage.setItem("theme", theme.value);
  }
});

function summary(data) {
  const n = data.problems.length;
  const sizes = Object.entries(data.queue_sizes).filter(([, s]) => s !== null)
    .map(([app, s]) => `${app} has ${s} in its queue`).join(", ");
  const head = n ? `${n} ${n === 1 ? "problem needs" : "problems need"} a decision.` : "Nothing needs fixing.";
  return sizes ? `${head} ${sizes}.` : "Neither queue could be read.";
}

function card(problem, canFix) {
  const el = $("problem").content.firstElementChild.cloneNode(true);
  el.querySelector("h2").textContent = problem.target || problem.title;
  el.querySelector(".release").textContent = `${problem.app}: ${problem.title}`;
  el.querySelector(".reason").textContent = problem.reason;
  el.querySelector(".why").textContent = problem.why;
  const list = el.querySelector(".options");
  for (const option of problem.options) {
    const button = document.createElement("button");
    button.type = "button";
    button.disabled = !canFix;
    if (option.recommended) button.classList.add("recommended");
    const label = document.createElement("strong");
    const plain = option.recommended ? `${option.label} (recommended)` : option.label;
    label.textContent = plain;
    const effect = document.createElement("span");
    effect.textContent = option.effect;
    button.append(label, effect);
    button.addEventListener("click", () => {
      if (option.deletes && !button.classList.contains("confirm")) {
        button.classList.add("confirm");
        label.textContent = `Tap again to confirm: ${option.label}`;
        setTimeout(() => {
          button.classList.remove("confirm");
          label.textContent = plain;
        }, CONFIRM_MS);
        return;
      }
      fix(problem, option, el);
    });
    const li = document.createElement("li");
    li.append(button);
    list.append(li);
  }
  return el;
}

async function fix(problem, option, el) {
  const buttons = el.querySelectorAll("button");
  const outcome = el.querySelector(".outcome");
  buttons.forEach((b) => { b.disabled = true; });
  outcome.hidden = false;
  outcome.textContent = "Working…";
  try {
    const r = await fetch("api/fix", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Queue-Fixes": "1" },
      body: JSON.stringify({ problem: problem.id, action: option.id }),
    });
    const body = await r.json();
    if (!r.ok) throw new Error(body.detail || `Error ${r.status}`);
    $("notice").hidden = false;
    $("notice").textContent = `${problem.target || problem.title}: ${body.message}`;
    await load();
  } catch (err) {
    outcome.textContent = err.message;
    buttons.forEach((b) => { b.disabled = false; });
  }
}

async function load() {
  $("refresh").disabled = true;
  $("summary").textContent = "Checking Sonarr and Radarr…";
  try {
    const r = await fetch("api/problems");
    if (!r.ok) throw new Error(`Error ${r.status}`);
    const data = await r.json();
    const lines = [summary(data)];
    for (const [app, why] of Object.entries(data.unreadable)) lines.push(`${app} could not be checked (${why}).`);
    if (data.problems.length && !data.can_fix) lines.push("This device can look but not run fixes.");
    $("summary").textContent = lines.join(" ");
    $("problems").replaceChildren(...data.problems.map((p) => card(p, data.can_fix)));
  } catch (err) {
    $("summary").textContent = `The queues could not be loaded. ${err.message}`;
  } finally {
    $("refresh").disabled = false;
  }
}

$("refresh").addEventListener("click", () => { $("notice").hidden = true; load(); });
load();
