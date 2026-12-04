/* ============================================================
   Słowo — Mobile-First Polish Vocabulary Trainer Frontend
   ============================================================ */

const state = {
  tab: "practice",
  level: "ALL",
  mode: "smart",
  count: 10,
  focus: "balanced",
  overview: null,
  // Active quiz state
  quiz: {
    questions: [],
    index: 0,
    score: 0,
    xp: 0,
    combo: 0,
    correctFirstPass: 0,
    totalOriginal: 0,
    missedMap: new Map(), // word_id -> {polish, english}
    answered: false,
    hintUsed: false,
    retryRoundStarted: false,
  },
  // Lexicon filters
  lexLevel: "ALL",
  lexStatus: "all",
  lexSearch: "",
  lexOffset: 0,
  lexItems: [],
  activeWord: null,
};

const $ = (id) => document.getElementById(id);

// --- API Helper ---

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

// --- Polish Speech (Web Speech API) ---

function speakPolish(text) {
  if (!text || !("speechSynthesis" in window)) return;
  try {
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "pl-PL";
    u.rate = 0.92;
    const voices = window.speechSynthesis.getVoices();
    const plVoice = voices.find((v) => v.lang && v.lang.toLowerCase().startsWith("pl"));
    if (plVoice) u.voice = plVoice;
    window.speechSynthesis.speak(u);
  } catch {
    // Gracefully ignore if browser blocks speech
  }
}

// --- Toast ---

let toastTimer = null;
function showToast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2400);
}

// --- Theme ---

function initTheme() {
  const saved = localStorage.getItem("slowo_theme");
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  const theme = saved || (prefersDark ? "dark" : "light");
  applyTheme(theme);
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("slowo_theme", theme);
  $("theme-icon").textContent = theme === "dark" ? "☀" : "☾";
}

// --- Navigation ---

function switchTab(tab) {
  state.tab = tab;
  document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  $("top-bar").classList.remove("hidden");
  $("bottom-nav").classList.remove("hidden");
  $("main-content").classList.remove("quiz-active");

  $(`view-${tab}`).classList.add("active");

  if (tab === "practice" || tab === "progress") {
    loadOverview();
  }
  if (tab === "lexicon") {
    loadLexicon();
  }
}

// --- Overview & Progress Rendering ---

async function loadOverview() {
  try {
    const data = await api("/api/overview");
    state.overview = data;
    renderPracticeHome(data);
    renderProgressTab(data);
  } catch (err) {
    showToast(err.message);
  }
}

function renderPracticeHome(data) {
  const { stats, summary } = data;
  $("streak-count").textContent = stats.current_streak;
  $("today-count").textContent = stats.today_count;
  $("daily-goal-label").textContent = stats.daily_goal;

  const pct = Math.min(1, stats.today_count / Math.max(1, stats.daily_goal));
  const circumference = 213.6;
  $("goal-ring-fill").style.strokeDashoffset = (circumference * (1 - pct)).toFixed(1);

  $("stat-due").textContent = summary.due_count;
  $("stat-mastered").textContent = summary.mastered_count;
  $("stat-xp").textContent = stats.total_xp;

  if (stats.today_count >= stats.daily_goal) {
    $("hero-heading").textContent = "Daily goal reached!";
  } else if (summary.due_count > 0) {
    $("hero-heading").textContent = `${summary.due_count} words ready for review`;
  } else {
    $("hero-heading").textContent = "Ready to expand your Polish?";
  }

  $("hero-meta").textContent = `${summary.mastered_count} mastered · ${summary.learning_count} learning · ${summary.new_count} new`;

  const weakBtn = $("btn-drill-weak");
  if (summary.struggling_count > 0) {
    $("weak-btn-count").textContent = summary.struggling_count;
    weakBtn.classList.remove("hidden");
  } else {
    weakBtn.classList.add("hidden");
  }
}

function renderProgressTab(data) {
  const { stats, summary, levels, weak_words, recent_sessions } = data;
  $("prog-accuracy").textContent = `${summary.accuracy}%`;
  $("prog-streak").textContent = `${stats.longest_streak}d`;
  $("prog-seen").textContent = `${summary.mastered_count + summary.learning_count}/${summary.total_words}`;
  $("prog-answers").textContent = summary.total_answers;
  $("daily-goal-select").value = String(stats.daily_goal);

  // CEFR Bars
  const barsEl = $("cefr-bars");
  barsEl.innerHTML = levels
    .map((lvl) => {
      const mPct = lvl.total ? (lvl.mastered / lvl.total) * 100 : 0;
      const lPct = lvl.total ? (lvl.learning / lvl.total) * 100 : 0;
      return `
        <div>
          <div class="cefr-row-top">
            <span><span class="badge badge-${lvl.level}">${lvl.level}</span></span>
            <span>${lvl.mastered} mastered · ${lvl.learning} learning / ${lvl.total}</span>
          </div>
          <div class="cefr-track">
            <div class="cefr-bar-mastered" style="width:${mPct.toFixed(1)}%"></div>
            <div class="cefr-bar-learning" style="width:${lPct.toFixed(1)}%"></div>
          </div>
        </div>
      `;
    })
    .join("");

  // Weak words
  const weakEl = $("weak-list");
  if (!weak_words.length) {
    weakEl.innerHTML = `<p class="empty-note">No struggling words right now — nice work!</p>`;
    $("btn-prog-drill-weak").classList.add("hidden");
  } else {
    $("btn-prog-drill-weak").classList.remove("hidden");
    weakEl.innerHTML = weak_words
      .map(
        (w) => `
        <div class="weak-item">
          <div>
            <strong>${escapeHtml(w.polish)}</strong>
            <span style="color:var(--ink-secondary)"> — ${escapeHtml(w.english)}</span>
          </div>
          <span class="badge badge-${w.level}">${w.level}</span>
        </div>
      `
      )
      .join("");
  }

  // Recent sessions
  const sessEl = $("session-list");
  if (!recent_sessions.length) {
    sessEl.innerHTML = `<p class="empty-note">Complete your first quiz to see session history.</p>`;
  } else {
    sessEl.innerHTML = recent_sessions
      .map((s) => {
        const acc = Math.round((s.correct_answers / Math.max(1, s.total_questions)) * 100);
        const dateStr = new Date(s.created_at).toLocaleDateString(undefined, {
          month: "short",
          day: "numeric",
        });
        return `
          <div class="session-item">
            <div>
              <strong>${escapeHtml(s.mode.replace("_", " "))}</strong>
              <span style="color:var(--ink-muted)"> · ${escapeHtml(s.level_filter)} · ${dateStr}</span>
            </div>
            <strong>${acc}% · +${s.xp_earned} XP</strong>
          </div>
        `;
      })
      .join("");
  }
}

// --- Quiz Engine ---

async function startQuiz(focusOverride = null) {
  const focus = focusOverride || "balanced";
  state.focus = focus;
  try {
    const data = await api("/api/quiz/start", {
      method: "POST",
      body: JSON.stringify({
        level: focus === "weak" ? "ALL" : state.level,
        mode: state.mode,
        count: state.count,
        focus,
      }),
    });

    state.quiz = {
      questions: data.questions,
      index: 0,
      score: 0,
      xp: 0,
      combo: 0,
      correctFirstPass: 0,
      totalOriginal: data.questions.length,
      missedMap: new Map(),
      answered: false,
      hintUsed: false,
      retryRoundStarted: false,
    };

    // Enter focused full-screen quiz mode
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    $("top-bar").classList.add("hidden");
    $("bottom-nav").classList.add("hidden");
    $("main-content").classList.add("quiz-active");
    $("view-quiz").classList.add("active");

    renderCurrentQuestion();
  } catch (err) {
    showToast(err.message);
  }
}

function renderCurrentQuestion() {
  const q = state.quiz.questions[state.quiz.index];
  if (!q) {
    finishQuizSession();
    return;
  }

  state.quiz.answered = false;
  state.quiz.hintUsed = false;

  const total = state.quiz.questions.length;
  const pct = (state.quiz.index / total) * 100;
  $("quiz-progress-fill").style.width = `${pct.toFixed(1)}%`;
  $("quiz-score").textContent = state.quiz.score;
  $("quiz-counter").textContent = q._isRetry
    ? `Retry · ${state.quiz.index + 1} / ${total}`
    : `${state.quiz.index + 1} / ${total}`;

  const lvlBadge = $("quiz-level-badge");
  lvlBadge.textContent = q.level;
  lvlBadge.className = `badge badge-${q.level}`;

  const comboEl = $("quiz-combo");
  if (state.quiz.combo >= 2) {
    comboEl.textContent = `🔥 ${state.quiz.combo}x`;
    comboEl.classList.remove("hidden");
  } else {
    comboEl.classList.add("hidden");
  }

  $("quiz-prompt-label").textContent = q.prompt_label;
  const mainEl = $("quiz-prompt-main");
  mainEl.textContent = q.prompt_main;
  mainEl.classList.toggle("sentence-prompt", q.quiz_type === "fill_blank");
  $("quiz-prompt-sub").textContent = q.prompt_sub || "";

  const speakBtn = $("btn-speak");
  if (q.speak_text) {
    speakBtn.classList.remove("hidden");
    speakBtn.onclick = () => speakPolish(q.speak_text);
  } else {
    speakBtn.classList.add("hidden");
  }

  $("feedback-sheet").classList.add("hidden");
  $("feedback-sheet").classList.remove("is-correct", "is-wrong");

  const optionsEl = $("options-list");
  const typeArea = $("type-area");

  if (q.quiz_type === "type_pl") {
    optionsEl.innerHTML = "";
    optionsEl.classList.add("hidden");
    typeArea.classList.remove("hidden");
    const input = $("type-input");
    input.value = "";
    input.disabled = false;
    $("btn-submit-type").disabled = false;
    $("type-hint-text").classList.add("hidden");
    $("type-hint-text").textContent = "";
    setTimeout(() => input.focus(), 60);
  } else {
    typeArea.classList.add("hidden");
    optionsEl.classList.remove("hidden");
    optionsEl.innerHTML = q.options
      .map(
        (opt, i) => `
        <button class="option-btn" type="button" data-idx="${i}">
          <span>${escapeHtml(opt)}</span>
        </button>
      `
      )
      .join("");
    optionsEl.querySelectorAll(".option-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const chosen = q.options[Number(btn.dataset.idx)];
        handleAnswer(chosen, btn);
      });
    });
  }
}

async function handleAnswer(userAnswer, clickedBtn = null) {
  if (state.quiz.answered) return;
  state.quiz.answered = true;

  const q = state.quiz.questions[state.quiz.index];

  // Disable inputs immediately
  $("options-list").querySelectorAll(".option-btn").forEach((b) => (b.disabled = true));
  $("type-input").disabled = true;
  $("btn-submit-type").disabled = true;

  try {
    const res = await api("/api/quiz/answer", {
      method: "POST",
      body: JSON.stringify({
        word_id: q.word_id,
        quiz_type: q.quiz_type,
        user_answer: userAnswer,
        expected_answer: q.correct_answer,
        hint_used: state.quiz.hintUsed,
      }),
    });

    const isCorrect = res.is_correct;

    // Highlight multiple choice buttons
    if (q.quiz_type !== "type_pl") {
      $("options-list").querySelectorAll(".option-btn").forEach((btn) => {
        const val = q.options[Number(btn.dataset.idx)];
        if (val.toLowerCase() === q.correct_answer.toLowerCase()) {
          btn.classList.add("correct");
        } else if (btn === clickedBtn && !isCorrect) {
          btn.classList.add("wrong");
        }
      });
    }

    if (isCorrect) {
      state.quiz.combo += 1;
      const modeBonus = ["fill_blank", "synonym", "type_pl"].includes(q.quiz_type) ? 5 : 0;
      const comboBonus = Math.min(15, (state.quiz.combo - 1) * 5);
      state.quiz.score += 10 + modeBonus + comboBonus;
      if (!q._isRetry) {
        state.quiz.correctFirstPass += 1;
      }
    } else {
      state.quiz.combo = 0;
      $("quiz-card").classList.add("shake");
      setTimeout(() => $("quiz-card").classList.remove("shake"), 350);

      // Re-queue missed word once at the end of the session (Enki-style immediate reinforcement)
      if (!q._isRetry) {
        state.quiz.missedMap.set(q.word_id, {
          polish: q.polish,
          english: q.english,
        });
        state.quiz.questions.push({ ...q, _isRetry: true });
      }
    }

    state.quiz.xp += res.srs.xp_gain;
    $("quiz-score").textContent = state.quiz.score;

    renderFeedbackSheet(res, q);
  } catch (err) {
    state.quiz.answered = false;
    showToast(err.message);
  }
}

function renderFeedbackSheet(res, q) {
  const sheet = $("feedback-sheet");
  sheet.classList.remove("hidden", "is-correct", "is-wrong");
  sheet.classList.add(res.is_correct ? "is-correct" : "is-wrong");

  $("feedback-status").textContent = res.is_correct
    ? q._isRetry
      ? "Got it on retry!"
      : "Correct!"
    : `Answer: ${q.correct_answer}`;
  $("feedback-interval").textContent = `Next review ${res.srs.next_review_label}`;

  const warnEl = $("feedback-warning");
  if (res.diacritic_warning) {
    warnEl.textContent = `Watch the Polish diacritics: "${q.correct_answer}"`;
    warnEl.classList.remove("hidden");
  } else {
    warnEl.classList.add("hidden");
  }

  $("feedback-pl").textContent = q.polish;
  $("feedback-en").textContent = `— ${q.english}`;
  $("btn-speak-feedback").onclick = () => speakPolish(q.polish);

  const gramEl = $("feedback-grammar");
  if (q.grammar_note) {
    gramEl.textContent = q.grammar_note;
    gramEl.classList.remove("hidden");
  } else {
    gramEl.classList.add("hidden");
  }

  const exWrap = $("feedback-example");
  if (q.example_pl) {
    $("feedback-ex-pl").textContent = q.example_pl;
    $("feedback-ex-en").textContent = q.example_en || "";
    exWrap.classList.remove("hidden");
  } else {
    exWrap.classList.add("hidden");
  }

  const synEl = $("feedback-syns");
  if (q.synonyms && q.synonyms.length) {
    synEl.textContent = `Synonyms: ${q.synonyms.join(", ")}`;
    synEl.classList.remove("hidden");
  } else {
    synEl.classList.add("hidden");
  }

  const isLast = state.quiz.index >= state.quiz.questions.length - 1;
  $("btn-next-question").textContent = isLast ? "Finish Session" : "Continue";
  sheet.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function finishQuizSession() {
  const { totalOriginal, correctFirstPass, score, xp, missedMap } = state.quiz;
  const accuracy = Math.round((correctFirstPass / Math.max(1, totalOriginal)) * 100);

  try {
    await api("/api/quiz/complete", {
      method: "POST",
      body: JSON.stringify({
        mode: state.mode,
        level_filter: state.focus === "weak" ? "WEAK" : state.level,
        total_questions: totalOriginal,
        correct_answers: correctFirstPass,
        score,
        xp_earned: xp,
      }),
    });
  } catch {
    // Non-blocking
  }

  $("view-quiz").classList.remove("active");
  $("view-summary").classList.add("active");
  $("quiz-progress-fill").style.width = "100%";

  $("summary-title").textContent =
    accuracy >= 90 ? "Świetna robota!" : accuracy >= 70 ? "Dobra passa!" : "Dobry trening!";
  $("sum-accuracy").textContent = `${accuracy}%`;
  $("sum-score").textContent = score;
  $("sum-xp").textContent = `+${xp}`;

  const missedWrap = $("summary-missed");
  const missedList = $("summary-missed-list");
  if (missedMap.size > 0) {
    missedWrap.classList.remove("hidden");
    missedList.innerHTML = Array.from(missedMap.values())
      .map(
        (m) => `
        <li>
          <strong>${escapeHtml(m.polish)}</strong>
          <span style="color:var(--ink-secondary)">${escapeHtml(m.english)}</span>
        </li>
      `
      )
      .join("");
  } else {
    missedWrap.classList.add("hidden");
  }
}

// --- Lexicon Tab ---

let searchDebounce = null;
const LEX_PAGE_SIZE = 80;

async function loadLexicon(append = false) {
  if (!append) {
    state.lexOffset = 0;
    state.lexItems = [];
  }
  const params = new URLSearchParams({
    level: state.lexLevel,
    status: state.lexStatus,
    search: state.lexSearch,
    limit: String(LEX_PAGE_SIZE),
    offset: String(state.lexOffset),
  });
  try {
    const data = await api(`/api/words?${params.toString()}`);
    state.lexItems = append ? [...state.lexItems, ...data.words] : data.words;
    state.lexOffset = state.lexItems.length;

    $("lexicon-count").textContent = `Showing ${state.lexItems.length} of ${data.total} words`;
    const listEl = $("word-list");
    const moreBtn = $("btn-lexicon-more");

    if (!state.lexItems.length) {
      listEl.innerHTML = `<p class="empty-note" style="padding:18px 4px">No matching words found.</p>`;
      moreBtn.classList.add("hidden");
      return;
    }

    listEl.innerHTML = state.lexItems
      .map((w) => {
        const dots = Array.from({ length: 5 }, (_, i) => {
          const cls =
            w.struggle_score >= 1.5 && i === 0
              ? "mastery-dot struggle"
              : i < w.mastery
              ? "mastery-dot filled"
              : "mastery-dot";
          return `<span class="${cls}"></span>`;
        }).join("");
        return `
          <button class="word-row" type="button" data-id="${w.id}">
            <div>
              <span class="word-row-pl">${escapeHtml(w.polish)}</span>
              <span class="word-row-en">${escapeHtml(w.english)}</span>
            </div>
            <div class="word-row-right">
              <span class="badge badge-${w.level}">${w.level}</span>
              <div class="mastery-dots" title="${escapeHtml(w.mastery_label)}">${dots}</div>
            </div>
          </button>
        `;
      })
      .join("");

    const byId = new Map(state.lexItems.map((w) => [w.id, w]));
    listEl.querySelectorAll(".word-row").forEach((row) => {
      row.addEventListener("click", () => openWordModal(byId.get(Number(row.dataset.id))));
    });

    if (state.lexItems.length < data.total) {
      moreBtn.textContent = `Load More (${data.total - state.lexItems.length} remaining)`;
      moreBtn.classList.remove("hidden");
    } else {
      moreBtn.classList.add("hidden");
    }
  } catch (err) {
    showToast(err.message);
  }
}

function openWordModal(w) {
  if (!w) return;
  state.activeWord = w;
  const lvl = $("modal-level");
  lvl.textContent = `${w.level} · ${w.pos}`;
  lvl.className = `badge badge-${w.level}`;

  $("modal-pl").textContent = w.polish;
  $("modal-en").textContent = w.english;
  $("modal-meta").textContent = [w.category, w.grammar_note].filter(Boolean).join(" · ");
  $("btn-modal-speak").onclick = () => speakPolish(w.polish);

  if (w.example_pl) {
    $("modal-ex-pl").textContent = w.example_pl;
    $("modal-ex-en").textContent = w.example_en || "";
    $("modal-example").classList.remove("hidden");
  } else {
    $("modal-example").classList.add("hidden");
  }

  if (w.synonyms && w.synonyms.length) {
    $("modal-syns").textContent = `Synonyms: ${w.synonyms.join(", ")}`;
    $("modal-syns").classList.remove("hidden");
  } else {
    $("modal-syns").classList.add("hidden");
  }

  $("modal-srs-bar").textContent =
    `Status: ${w.mastery_label} · Correct: ${w.correct_count} · Wrong: ${w.wrong_count} · Next: ${w.next_review_label}`;

  $("btn-delete-word").classList.toggle("hidden", !w.is_custom);
  $("word-modal").classList.remove("hidden");
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// --- Event Listeners ---

function bindEvents() {
  $("theme-toggle").addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    applyTheme(current === "dark" ? "light" : "dark");
  });

  // Bottom navigation
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Practice config pills
  $("level-pills").addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    state.level = btn.dataset.level;
    $("level-pills").querySelectorAll(".pill").forEach((p) => p.classList.toggle("active", p === btn));
  });

  $("mode-grid").addEventListener("click", (e) => {
    const card = e.target.closest(".mode-card");
    if (!card) return;
    state.mode = card.dataset.mode;
    $("mode-grid").querySelectorAll(".mode-card").forEach((c) => c.classList.toggle("active", c === card));
  });

  $("length-pills").addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    state.count = Number(btn.dataset.count);
    $("length-pills").querySelectorAll(".pill").forEach((p) => p.classList.toggle("active", p === btn));
  });

  $("btn-start-quiz").addEventListener("click", () => startQuiz("balanced"));
  $("btn-drill-weak").addEventListener("click", () => startQuiz("weak"));
  $("btn-prog-drill-weak").addEventListener("click", () => startQuiz("weak"));

  // Active quiz controls
  $("btn-exit-quiz").addEventListener("click", () => switchTab("practice"));
  $("btn-next-question").addEventListener("click", () => {
    state.quiz.index += 1;
    renderCurrentQuestion();
  });

  // Typing mode + diacritic buttons
  $("diacritic-bar").addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn || $("type-input").disabled) return;
    const input = $("type-input");
    const start = input.selectionStart ?? input.value.length;
    const end = input.selectionEnd ?? input.value.length;
    const ch = btn.dataset.char;
    input.value = input.value.slice(0, start) + ch + input.value.slice(end);
    input.focus();
    input.setSelectionRange(start + ch.length, start + ch.length);
  });

  $("btn-type-hint").addEventListener("click", () => {
    const q = state.quiz.questions[state.quiz.index];
    if (!q) return;
    state.quiz.hintUsed = true;
    const hintEl = $("type-hint-text");
    const firstLetters = q.correct_answer.slice(0, Math.min(2, q.correct_answer.length));
    hintEl.textContent = q.hint_text
      ? `Starts with "${firstLetters}…" · ${q.hint_text}`
      : `Starts with "${firstLetters}…" (${q.correct_answer.length} chars)`;
    hintEl.classList.remove("hidden");
  });

  $("btn-submit-type").addEventListener("click", () => {
    const val = $("type-input").value.trim();
    if (!val) return;
    handleAnswer(val);
  });

  $("type-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (state.quiz.answered) {
        $("btn-next-question").click();
      } else if ($("type-input").value.trim()) {
        handleAnswer($("type-input").value.trim());
      }
    }
  });

  // Summary actions
  $("btn-summary-again").addEventListener("click", () => startQuiz(state.focus));
  $("btn-summary-home").addEventListener("click", () => switchTab("practice"));

  // Lexicon filters
  $("lex-level-pills").addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    state.lexLevel = btn.dataset.level;
    $("lex-level-pills").querySelectorAll(".pill").forEach((p) => p.classList.toggle("active", p === btn));
    loadLexicon();
  });

  $("lex-status-select").addEventListener("change", (e) => {
    state.lexStatus = e.target.value;
    loadLexicon();
  });

  $("lexicon-search").addEventListener("input", (e) => {
    state.lexSearch = e.target.value;
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => loadLexicon(false), 200);
  });

  $("btn-lexicon-more").addEventListener("click", () => loadLexicon(true));

  // Word detail modal
  $("btn-close-word-modal").addEventListener("click", () => $("word-modal").classList.add("hidden"));
  $("word-modal").addEventListener("click", (e) => {
    if (e.target === $("word-modal")) $("word-modal").classList.add("hidden");
  });

  $("btn-reset-word").addEventListener("click", async () => {
    if (!state.activeWord) return;
    await api(`/api/words/${state.activeWord.id}/reset`, { method: "POST" });
    $("word-modal").classList.add("hidden");
    showToast("Word progress reset");
    loadLexicon();
  });

  $("btn-delete-word").addEventListener("click", async () => {
    if (!state.activeWord) return;
    await api(`/api/words/${state.activeWord.id}`, { method: "DELETE" });
    $("word-modal").classList.add("hidden");
    showToast("Custom word deleted");
    loadLexicon();
  });

  // Add word modal
  $("btn-open-add-word").addEventListener("click", () => {
    $("add-word-form").reset();
    $("add-word-error").classList.add("hidden");
    $("add-word-modal").classList.remove("hidden");
  });
  $("btn-close-add-modal").addEventListener("click", () => $("add-word-modal").classList.add("hidden"));
  $("add-word-modal").addEventListener("click", (e) => {
    if (e.target === $("add-word-modal")) $("add-word-modal").classList.add("hidden");
  });

  $("add-word-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const synsRaw = String(fd.get("synonyms") || "");
    const payload = {
      polish: String(fd.get("polish") || "").trim(),
      english: String(fd.get("english") || "").trim(),
      level: String(fd.get("level") || "B1"),
      pos: String(fd.get("pos") || "noun"),
      grammar_note: String(fd.get("grammar_note") || "").trim(),
      example_pl: String(fd.get("example_pl") || "").trim(),
      example_en: String(fd.get("example_en") || "").trim(),
      synonyms: synsRaw ? synsRaw.split(",").map((s) => s.trim()).filter(Boolean) : [],
    };
    try {
      await api("/api/words", { method: "POST", body: JSON.stringify(payload) });
      $("add-word-modal").classList.add("hidden");
      showToast(`Added "${payload.polish}" to lexicon`);
      loadLexicon();
    } catch (err) {
      $("add-word-error").textContent = err.message;
      $("add-word-error").classList.remove("hidden");
    }
  });

  // Settings
  $("daily-goal-select").addEventListener("change", async (e) => {
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({ daily_goal: Number(e.target.value) }),
    });
    showToast("Daily goal updated");
    loadOverview();
  });
}

// --- Boot ---

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  bindEvents();
  loadOverview();
});
