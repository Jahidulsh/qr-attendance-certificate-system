// Shared code for every AttendX page: requests, dates, icons, the menu, pop-ups and 3D tilt.

const $ = (selector, root = document) => root.querySelector(selector);

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

async function api(url, options = {}) {
  const isFile = options.body instanceof FormData;
  const response = await fetch(url, {
    ...options,
    headers: isFile ? {} : { "Content-Type": "application/json" }
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || "The server did not answer. Try again.");
  return body;
}

// ---------- Icons (Lucide) ----------
const ICONS = {
  "calendar-days": '<path d="M8 2v3" /> <path d="M16 2v3" /> <rect x="3" y="3" width="18" height="18" rx="2" /> <path d="M3 9h18" /> <path d="M8 13h.01" /> <path d="M12 13h.01" /> <path d="M16 13h.01" /> <path d="M8 17h.01" /> <path d="M12 17h.01" /> <path d="M16 17h.01" />',
  "plus": '<path d="M5 12h14" /> <path d="M12 5v14" />',
  "users": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /> <path d="M16 3.128a4 4 0 0 1 0 7.744" /> <path d="M22 21v-2a4 4 0 0 0-3-3.87" /> <circle cx="9" cy="7" r="4" />',
  "video": '<path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5" /> <rect x="2" y="6" width="14" height="12" rx="2" />',
  "file-question": '<path d="M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z" /> <path d="M9 9.5a3 2.5 0 0 1 6 0c0 2-2 2-3 3.5" /> <path d="M12 17h.01" />',
  "list-checks": '<path d="M13 5h8" /> <path d="M13 12h8" /> <path d="M13 19h8" /> <path d="m3 17 2 2 4-4" /> <path d="m3 7 2 2 4-4" />',
  "trophy": '<path d="M10 14.66V17a1 1 0 0 1-1 1 2 2 0 0 0-2 2v2" /> <path d="M14 14.66V17a1 1 0 0 0 1 1 2 2 0 0 1 2 2v2" /> <path d="M17.916 10H19.5A2.5 2.5 0 0 0 22 7.5V5a1 1 0 0 0-1-1h-3" /> <path d="M4 22h16" /> <path d="M6 9a6 6 0 0 0 12 0V3a1 1 0 0 0-1-1H7a1 1 0 0 0-1 1z" /> <path d="M6.084 10H4.5A2.5 2.5 0 0 1 2 7.5V5a1 1 0 0 1 1-1h3" />',
  "chart-column": '<path d="M3 3v16a2 2 0 0 0 2 2h16" /> <path d="M18 17V9" /> <path d="M13 17V5" /> <path d="M8 17v-3" />',
  "award": '<path d="m15.477 12.89 1.515 8.526a.5.5 0 0 1-.81.47l-3.58-2.687a1 1 0 0 0-1.197 0l-3.586 2.686a.5.5 0 0 1-.81-.469l1.514-8.526" /> <circle cx="12" cy="8" r="6" />',
  "user": '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2" /> <circle cx="12" cy="7" r="4" />',
  "log-out": '<path d="m16 17 5-5-5-5" /> <path d="M21 12H9" /> <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />',
  "menu": '<path d="M4 5h16" /> <path d="M4 12h16" /> <path d="M4 19h16" />',
  "x": '<path d="M18 6 6 18" /> <path d="m6 6 12 12" />',
  "search": '<path d="m21 21-4.34-4.34" /> <circle cx="11" cy="11" r="8" />',
  "qr-code": '<rect width="5" height="5" x="3" y="3" rx="1" /> <rect width="5" height="5" x="16" y="3" rx="1" /> <rect width="5" height="5" x="3" y="16" rx="1" /> <path d="M21 16h-3a2 2 0 0 0-2 2v3" /> <path d="M21 21v.01" /> <path d="M12 7v3a2 2 0 0 1-2 2H7" /> <path d="M3 12h.01" /> <path d="M12 3h.01" /> <path d="M12 16v.01" /> <path d="M16 12h1" /> <path d="M21 12v.01" /> <path d="M12 21v-1" />',
  "map-pin": '<path d="M20 10c0 4.993-5.539 10.193-7.399 11.799a1 1 0 0 1-1.202 0C9.539 20.193 4 14.993 4 10a8 8 0 0 1 16 0" /> <circle cx="12" cy="10" r="3" />',
  "download": '<path d="M12 15V3" /> <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /> <path d="m7 10 5 5 5-5" />',
  "check": '<path d="M20 6 9 17l-5-5" />',
  "arrow-right": '<path d="M5 12h14" /> <path d="m12 5 7 7-7 7" />',
  "arrow-left": '<path d="m12 19-7-7 7-7" /> <path d="M19 12H5" />',
  "pencil": '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z" /> <path d="m15 5 4 4" />',
  "trash-2": '<path d="M10 11v6" /> <path d="M14 11v6" /> <path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6" /> <path d="M3 6h18" /> <path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2" />',
  "camera": '<path d="M13.997 4a2 2 0 0 1 1.76 1.05l.486.9A2 2 0 0 0 18.003 7H20a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h1.997a2 2 0 0 0 1.759-1.048l.489-.904A2 2 0 0 1 10.004 4z" /> <circle cx="12" cy="13" r="3" />',
  "link": '<path d="m11 6 1.5-1.5a5 5 0 0 1 8.415 3.51A5 5 0 0 1 19.5 11.5L18 13" /> <path d="m13 18-1.5 1.5a5 5 0 0 1-8.415-3.51A5 5 0 0 1 4.5 12.5L6 11" /> <path d="m9 15 6-6" />',
  "globe": '<circle cx="12" cy="12" r="10" /> <path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20" /> <path d="M2 12h20" />',
  "star": '<path d="M11.525 2.295a.53.53 0 0 1 .95 0l2.31 4.679a2.12 2.12 0 0 0 1.595 1.16l5.166.756a.53.53 0 0 1 .294.904l-3.736 3.638a2.12 2.12 0 0 0-.611 1.878l.882 5.14a.53.53 0 0 1-.771.56l-4.618-2.428a2.12 2.12 0 0 0-1.973 0L6.396 21.01a.53.53 0 0 1-.77-.56l.881-5.139a2.12 2.12 0 0 0-.611-1.879L2.16 9.795a.53.53 0 0 1 .294-.906l5.165-.755a2.12 2.12 0 0 0 1.597-1.16z" />',
  "lock": '<rect width="18" height="11" x="3" y="11" rx="2" ry="2" /> <path d="M7 11V7a5 5 0 0 1 10 0v4" />',
  "medal": '<path d="M7.21 15 2.66 7.14a2 2 0 0 1 .13-2.2L4.4 2.8A2 2 0 0 1 6 2h12a2 2 0 0 1 1.6.8l1.6 2.14a2 2 0 0 1 .14 2.2L16.79 15" /> <path d="M11 12 5.12 2.2" /> <path d="m13 12 5.88-9.8" /> <path d="M8 7h8" /> <circle cx="12" cy="17" r="5" /> <path d="M12 18v-2h-.5" />',
  "target": '<circle cx="12" cy="12" r="10" /> <circle cx="12" cy="12" r="6" /> <circle cx="12" cy="12" r="2" />',
  "flame": '<path d="M12 3q1 4 4 6.5t3 5.5a1 1 0 0 1-14 0 5 5 0 0 1 1-3 1 1 0 0 0 5 0c0-2-1.5-3-1.5-5q0-2 2.5-4" />',
  "crown": '<path d="M11.562 3.266a.5.5 0 0 1 .876 0L15.39 8.87a1 1 0 0 0 1.516.294L21.183 5.5a.5.5 0 0 1 .798.519l-2.834 10.246a1 1 0 0 1-.956.734H5.81a1 1 0 0 1-.957-.734L2.02 6.02a.5.5 0 0 1 .798-.519l4.276 3.664a1 1 0 0 0 1.516-.294z" /> <path d="M5 21h14" />',
  "layers": '<path d="M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z" /> <path d="M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12" /> <path d="M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17" />',
  "clock": '<circle cx="12" cy="12" r="10" /> <path d="M12 6v6l4 2" />',
  "upload": '<path d="M12 3v12" /> <path d="m17 8-5-5-5 5" /> <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />',
  "circle-alert": '<circle cx="12" cy="12" r="10" /> <line x1="12" x2="12" y1="8" y2="12" /> <line x1="12" x2="12.01" y1="16" y2="16" />',
  "copy": '<rect width="14" height="14" x="8" y="8" rx="2" ry="2" /> <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />',
  "school": '<path d="M14 21v-3a2 2 0 0 0-4 0v3" /> <path d="M18 4.933V21" /> <path d="m4 6 7.106-3.79a2 2 0 0 1 1.788 0L20 6" /> <path d="m6 11-3.52 2.147a1 1 0 0 0-.48.854V19a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-5a1 1 0 0 0-.48-.853L18 11" /> <path d="M6 4.933V21" /> <circle cx="12" cy="9" r="2" />'
};

function icon(name) {
  return `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}

function iso(name, colour = "") {
  return `<span class="iso ${colour ? `iso-${colour}` : ""}" aria-hidden="true">${icon(name)}</span>`;
}

// ---------- Text and dates ----------
const count = (number, word) => `${number} ${word}${number === 1 ? "" : "s"}`;

function formatDate(value) {
  const day = new Date(`${value}T00:00:00`);
  return Number.isNaN(day.getTime())
    ? value : day.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

function formatTime(value) {
  const time = new Date(`2000-01-01T${value}`);
  return Number.isNaN(time.getTime())
    ? "end of the day" : time.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

// The database saves times in UTC. This shows them in the time of the person's own device.
function formatSaved(value) {
  const time = new Date(`${String(value).replace(" ", "T")}Z`);
  return Number.isNaN(time.getTime()) ? value : time.toLocaleString("en-GB", {
    day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", hour12: true
  });
}

const EVENT_TYPES = {
  online_attendance: { name: "Online event", icon: "video", colour: "blue" },
  onsite_attendance: { name: "On-site event", icon: "map-pin", colour: "green" },
  quiz: { name: "Quiz", icon: "file-question", colour: "" }
};
const eventSchedule = (event) =>
  `${formatDate(event.event_date)}, closes ${event.end_time ? formatTime(event.end_time) : "at the end of the day"}`;
const eventLink = (page, event) => `${page}${page.includes("?") ? "&" : "?"}event=${encodeURIComponent(event.event_id)}`;

// ---------- Messages ----------
function noteHtml(message, kind = "") {
  const picture = { good: "check", bad: "circle-alert", warning: "circle-alert" }[kind] || "circle-alert";
  return `<div class="note ${kind ? `note-${kind}` : ""}">${icon(picture)}<span>${escapeHtml(message)}</span></div>`;
}

function showNotice(message, kind = "good", target = $("#notice")) {
  target.innerHTML = message ? noteHtml(message, kind) : "";
  if (message) target.scrollIntoView({ block: "nearest" });
}

async function whileBusy(button, label, work) {
  const original = button.innerHTML;
  button.disabled = true;
  button.textContent = label;
  try {
    await work();
  } catch (error) {
    showNotice(error.message, "bad");
  } finally {
    button.disabled = false;
    // The work may already have given the button a new label.
    if (button.textContent === label) button.innerHTML = original;
  }
}

// ---------- People ----------
function avatar(name, photoUrl, extra = "") {
  const letters = String(name || "?").trim().split(/\s+/).map((word) => word[0]);
  const initials = (letters[0] + (letters.length > 1 ? letters.at(-1) : "")).toUpperCase();
  return `<span class="avatar ${extra}" aria-hidden="true">${escapeHtml(initials)}${photoUrl ? `<img src="${escapeHtml(photoUrl)}" alt="">` : ""}</span>`;
}

const profileLink = (role, id) => `/profile.html?role=${role}&id=${encodeURIComponent(id)}`;

function personCell(row) {
  const name = row.has_account
    ? `<a class="link" href="${profileLink("student", row.student_id)}">${escapeHtml(row.full_name)}</a>`
    : escapeHtml(row.full_name);
  return `<span class="flex items-center gap-3">${avatar(row.full_name, row.photo_url)}<span>${name}</span></span>`;
}

// ---------- Pop-ups ----------
function popup(html) {
  const dialog = document.createElement("dialog");
  dialog.className = "pop";
  dialog.innerHTML = html;
  document.body.append(dialog);
  dialog.addEventListener("close", () => dialog.remove());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog || event.target.closest("[data-close]")) dialog.close();
  });
  dialog.showModal();
  return dialog;
}

function askFirst(title, text, action) {
  return new Promise((resolve) => {
    const dialog = popup(`
      <h2 class="text-xl font-black">${escapeHtml(title)}</h2>
      <p class="muted mt-2">${escapeHtml(text)}</p>
      <div class="mt-6 flex flex-wrap gap-3">
        <button type="button" class="btn" data-yes>${escapeHtml(action)}</button>
        <button type="button" class="btn btn-plain" data-close>Cancel</button>
      </div>`);
    let answer = false;
    $("[data-yes]", dialog).addEventListener("click", () => { answer = true; dialog.close(); });
    dialog.addEventListener("close", () => resolve(answer));
  });
}

function drawQr(box, text, size) {
  box.replaceChildren();
  new QRCode(box, { text, width: size, height: size, correctLevel: QRCode.CorrectLevel.H });
  box.removeAttribute("title");
  return $("canvas", box)?.toDataURL("image/png") || $("img", box)?.src || "";
}

function showEventQr(event, message = "") {
  const link = new URL("/student.html", location.origin);
  link.searchParams.set("event", event.event_id);
  if (event.event_type === "onsite_attendance") link.searchParams.set("checkin_token", event.qr_token);
  const onlyHere = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  const next = nextAction(event);
  const dialog = popup(`
    ${message ? `<div class="mb-4">${noteHtml(message, "good")}</div>` : ""}
    <h2 class="pr-8 text-xl font-black">${escapeHtml(event.title)}</h2>
    <p class="muted mt-1 text-sm">Students scan this code to open the check-in page.</p>
    <div id="qr-image" class="mx-auto mt-5 w-fit rounded-xl border-8 border-white bg-white p-2" style="box-shadow: 0 0 0 1px #d5deeb, 0 8px 0 #c3cfe2"></div>
    ${onlyHere ? `<div class="mt-6">${noteHtml("Phones cannot open this code yet, because AttendX is open at 127.0.0.1. Open it with this computer's network address first, then show the code again.", "warning")}</div>` : ""}
    <div class="mt-6 flex flex-wrap gap-3">
      <a id="download-qr" class="btn">${icon("download")}Download QR image</a>
      ${message && next && next.href ? `<a class="btn btn-sun" href="${next.href}">${escapeHtml(next.label)}</a>` : ""}
      <button type="button" class="btn btn-plain" data-close>Close</button>
    </div>`);
  const image = drawQr($("#qr-image", dialog), link.href, 240);
  const download = $("#download-qr", dialog);
  download.href = image;
  download.download = `${event.title.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "") || "event"}-qr.png`;
  return dialog;
}

// The most useful next step for a teacher, from the state of the event.
function nextAction(event) {
  if (event.event_type === "quiz") {
    if (!event.is_expired && !event.question_count) return { label: "Generate questions", href: eventLink("/teacher-question-generator.html", event), todo: "This quiz has no questions" };
    if (!event.is_expired && !event.questions_published) return { label: "Check and publish quiz", href: eventLink("/teacher-quiz.html", event), todo: "Students cannot see this quiz yet" };
    return { label: "View rankings", href: eventLink("/teacher.html?view=quiz-rankings", event) };
  }
  if (event.event_type === "online_attendance" && !event.is_expired) {
    if (!event.meeting_link) return { label: "Add meeting link", href: eventLink("/teacher.html?view=online-links", event), todo: "This online event has no meeting link" };
    if (!event.meeting_link_published) return { label: "Publish meeting link", href: eventLink("/teacher.html?view=online-links", event), todo: "Students cannot see the meeting link yet" };
  }
  if (event.event_type === "onsite_attendance" && !event.is_expired) return { label: "Show QR code", qr: true };
  return { label: "View attendance", href: eventLink("/teacher.html?view=attendance", event) };
}

// ---------- List for choosing an event ----------
function eventPicker({ search, list, events, selected, empty, onSelect }) {
  let current = selected;
  function draw() {
    const term = search.value.trim().toLowerCase();
    const found = events.filter((event) => event.title.toLowerCase().includes(term));
    list.innerHTML = found.length ? found.map((event) => `
      <button type="button" data-event-id="${event.event_id}" aria-pressed="${event.event_id === current}">
        <strong class="block break-words">${escapeHtml(event.title)}</strong>
        <small>${EVENT_TYPES[event.event_type].name}, ${escapeHtml(formatDate(event.event_date))}${event.is_expired ? ", ended" : ""}</small>
      </button>`).join("") : `<p class="empty">${escapeHtml(events.length ? "No event has that name." : empty)}</p>`;
  }
  search.addEventListener("input", draw);
  list.addEventListener("click", (event) => {
    const button = event.target.closest("[data-event-id]");
    if (!button) return;
    current = button.dataset.eventId;
    draw();
    const address = new URL(location.href);
    address.searchParams.set("event", current);
    history.replaceState(null, "", address);
    onSelect(events.find((item) => item.event_id === current));
  });
  draw();
  const start = events.find((event) => event.event_id === current);
  $("[aria-pressed=true]", list)?.scrollIntoView({ block: "nearest" });
  if (start) onSelect(start);
}

// ---------- Certificates ----------
function certificateCard(certificate, extra = "") {
  const isRank = certificate.certificate_type === "quiz_rank";
  return `<article class="card card-pad flex flex-wrap items-center justify-between gap-5">
    <div class="flex min-w-0 items-start gap-3">
      ${iso("award", certificate.is_available ? "" : "grey")}
      <div class="min-w-0">
        <h3 class="text-lg font-bold">${escapeHtml(certificate.event_title)}</h3>
        <p class="mt-1">${escapeHtml(certificate.full_name)}</p>
        <p class="muted text-sm">${isRank ? `Quiz certificate, rank ${escapeHtml(certificate.rank_position)}` : "Participation certificate"}, ${escapeHtml(formatDate(certificate.event_date))}</p>
        <p class="muted mt-1 break-all text-sm">Certificate ID: ${escapeHtml(certificate.certificate_id)}</p>
      </div>
    </div>
    <div class="flex flex-wrap items-center gap-4">
      ${certificate.is_available
        ? `<a class="btn" href="/api/public/certificates/${encodeURIComponent(certificate.certificate_id)}/download">${icon("download")}Download PDF</a>`
        : `<span class="chip chip-sun">${icon("clock")}Ready after the event ends</span>`}
      ${extra}
    </div>
  </article>`;
}

async function findCertificates(form) {
  const term = form.elements.search_value.value.trim();
  const found = await api(form.elements.search_type.value === "certificate"
    ? `/api/public/certificate/${encodeURIComponent(term)}`
    : `/api/public/certificates/${encodeURIComponent(term)}`);
  return Array.isArray(found) ? found : [found];
}

// ---------- Menu ----------
const MENUS = {
  teacher: [
    ["Events", [
      ["dashboard", "/teacher.html", "All events", "calendar-days"],
      ["create", "/teacher.html?view=create", "Create event", "plus"],
      ["attendance", "/teacher.html?view=attendance", "View attendance", "users"],
      ["online-links", "/teacher.html?view=online-links", "Online meeting links", "video"]]],
    ["Quizzes", [
      ["generator", "/teacher-question-generator.html", "Question generator", "layers"],
      ["quiz", "/teacher-quiz.html", "Quiz setup", "list-checks"],
      ["quiz-rankings", "/teacher.html?view=quiz-rankings", "Quiz rankings", "trophy"],
      ["answers", "/teacher-quiz-results.html", "Student answers", "chart-column"]]],
    ["Records", [
      ["certificates", "/teacher.html?view=certificates", "Search certificates", "award"]]],
    ["Account", [["profile", "/profile.html", "My profile", "user"]]]
  ],
  student: [
    ["Events", [["events", "/student.html", "All events", "calendar-days"]]],
    ["Records", [["certificates", "/student.html?view=certificates", "Show certificates", "award"]]],
    ["Account", [["profile", "/profile.html", "My profile", "user"]]]
  ]
};

function saved(key, value) {
  // Browser storage can be switched off, so a failure here must not stop the page.
  try {
    if (value === undefined) return JSON.parse(sessionStorage.getItem(key));
    if (value === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, JSON.stringify(value));
  } catch { /* The menu loads again from the server. */ }
  return null;
}

function drawMenu(account) {
  const page = document.body.dataset.page === "view"
    ? new URLSearchParams(location.search).get("view") || document.body.dataset.home
    : document.body.dataset.page;
  $("#side").innerHTML = `
    <a class="side-top" href="/"><span class="logo">Attend<b>X</b></span></a>
    <nav aria-label="Main menu">${MENUS[account.role].map(([title, items]) => `
      <h2>${title}</h2>${items.map(([key, href, label, picture]) =>
        `<a href="${href}" ${key === page ? 'aria-current="page"' : ""}>${icon(picture)}${label}</a>`).join("")}`).join("")}
    </nav>
    <div class="side-me">
      <a href="/profile.html">${avatar(account.full_name, account.photo_url)}
        <span class="min-w-0"><strong class="block truncate">${escapeHtml(account.full_name)}</strong>
        <small class="block truncate text-slate-300">${account.role === "teacher" ? "Teacher" : "Student"} ${escapeHtml(account.user_id)}</small></span></a>
      <button id="logout" type="button" class="mt-2 flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left font-semibold text-slate-200 hover:bg-white/10">${icon("log-out")}Sign out</button>
    </div>`;
  $("#logout").addEventListener("click", async () => {
    saved("attendx-account", null);
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    location.assign("/");
  });
}

async function loadAccount() {
  const account = await api("/api/auth/me");
  const before = saved("attendx-account");
  saved("attendx-account", account);
  if (JSON.stringify(before) !== JSON.stringify(account)) drawMenu(account);
  return account;
}

function setUpFrame() {
  const side = $("#side");
  if (!side) return;
  const toggle = $("#menu-toggle");
  const setOpen = (open) => {
    side.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
  };
  toggle.innerHTML = `${icon("menu")}Menu`;
  toggle.addEventListener("click", () => setOpen(!side.classList.contains("open")));
  document.addEventListener("click", (event) => {
    if (!event.target.closest("#side, #menu-toggle")) setOpen(false);
  });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") setOpen(false); });
  // Draw at once from the last page, so the menu does not blink, then check with the server.
  const known = saved("attendx-account");
  if (known && MENUS[known.role]) drawMenu(known);
}

// ---------- 3D tilt ----------
if (matchMedia("(hover: hover) and (prefers-reduced-motion: no-preference)").matches) {
  let tilted = null;
  document.addEventListener("pointermove", (event) => {
    const block = event.target.closest?.("[data-tilt]");
    if (tilted && tilted !== block) {
      tilted.style.removeProperty("--rx");
      tilted.style.removeProperty("--ry");
    }
    tilted = block;
    if (!block) return;
    const box = block.getBoundingClientRect();
    const strength = Number(block.dataset.tilt) || 7;
    block.style.setProperty("--ry", `${((event.clientX - box.left) / box.width - 0.5) * strength}deg`);
    block.style.setProperty("--rx", `${(0.5 - (event.clientY - box.top) / box.height) * strength}deg`);
  });
}

// Put an icon into every element that names one, such as <i data-icon="plus"></i>.
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-icon]").forEach((element) => {
    element.outerHTML = element.dataset.iso === undefined
      ? icon(element.dataset.icon) : iso(element.dataset.icon, element.dataset.iso);
  });
});
