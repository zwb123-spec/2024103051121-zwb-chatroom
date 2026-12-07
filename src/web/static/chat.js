(function () {
  "use strict";

  const initial = JSON.parse(document.getElementById("initial-data").textContent);
  const ME = initial.nickname;

  const listEl = document.getElementById("message-list");
  const onlineListEl = document.getElementById("online-list");
  const onlineCountEl = document.getElementById("online-count");
  const onlineBadgeEl = document.getElementById("online-badge");
  const bannerEl = document.getElementById("degrade-banner");
  const hintEl = document.getElementById("history-hint");
  const loadOlderBtn = document.getElementById("load-older");
  const toastEl = document.getElementById("error-toast");
  const formEl = document.getElementById("send-form");
  const inputEl = document.getElementById("content");
  const counterEl = document.getElementById("counter");
  const sendBtn = document.getElementById("send-btn");

  const state = {
    byKey: new Map(),
    order: [],
    oldestSeq: null,
    hasMore: true,
    toastTimer: null,
  };

  function atBottom() {
    return listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight < 70;
  }

  function sortAndTrack() {
    state.order = Array.from(state.byKey.values()).sort((a, b) => a.seq - b.seq);
    if (state.order.length) {
      state.oldestSeq = state.order[0].seq;
    }
  }

  function merge(messages) {
    let changed = false;
    messages.forEach((msg) => {
      if (!state.byKey.has(msg.key)) {
        state.byKey.set(msg.key, msg);
        changed = true;
      }
    });
    if (!changed) return false;
    sortAndTrack();
    renderMessages();
    return true;
  }

  function formatTime(ts) {
    const d = new Date(ts);
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function createMessageEl(msg) {
    const self = msg.nickname === ME;
    const wrap = document.createElement("div");
    wrap.className = "msg" + (self ? " self" : "");

    const avatar = document.createElement("span");
    avatar.className = "avatar";
    avatar.textContent = (msg.nickname || "?").charAt(0).toUpperCase();

    const body = document.createElement("div");
    body.className = "msg-body";

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const nick = document.createElement("span");
    nick.className = "msg-nick";
    nick.textContent = self ? "我" : msg.nickname;
    const time = document.createElement("span");
    time.className = "msg-time";
    time.textContent = formatTime(msg.ts);
    meta.append(nick, time);

    const text = document.createElement("div");
    text.className = "msg-text";
    text.textContent = msg.content;

    body.append(meta, text);
    wrap.append(avatar, body);
    return wrap;
  }

  function renderMessages() {
    const stick = atBottom();
    const prevHeight = listEl.scrollHeight;
    const prevTop = listEl.scrollTop;
    listEl.innerHTML = "";

    if (!state.order.length) {
      const tip = document.createElement("div");
      tip.className = "empty-tip";
      tip.textContent = "还没有消息，来发第一条吧";
      listEl.appendChild(tip);
      return;
    }
    state.order.forEach((msg) => listEl.appendChild(createMessageEl(msg)));
    if (stick) {
      listEl.scrollTop = listEl.scrollHeight;
    } else {
      listEl.scrollTop = prevTop + (listEl.scrollHeight - prevHeight);
    }
  }

  function renderOnline(users, count) {
    const total = typeof count === "number" ? count : (users || []).length;
    onlineCountEl.textContent = `在线 ${total} 人`;
    onlineBadgeEl.textContent = String(total);
    onlineListEl.innerHTML = "";
    (users || []).forEach((name) => {
      const li = document.createElement("li");
      const avatar = document.createElement("span");
      avatar.className = "avatar";
      avatar.textContent = name.charAt(0).toUpperCase();
      const span = document.createElement("span");
      span.textContent = name;
      li.append(avatar, span);
      onlineListEl.appendChild(li);
    });
  }

  function toggleBanner(degraded) {
    if (typeof degraded === "boolean") {
      bannerEl.classList.toggle("hidden", !degraded);
    }
  }

  function showToast(message) {
    toastEl.textContent = message;
    toastEl.classList.remove("hidden");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 4000);
  }

  function hideToast() {
    toastEl.classList.add("hidden");
  }

  async function poll() {
    if (document.hidden) return;
    try {
      const res = await fetch("/api/messages", { headers: { Accept: "application/json" } });
      if (res.status === 401) {
        window.location.href = "/login";
        return;
      }
      if (!res.ok) return;
      const data = await res.json();
      merge(data.messages);
      renderOnline(data.online, data.online_count);
      toggleBanner(data.degraded);
    } catch (err) {
      /* 网络抖动时静默，下一轮继续 */
    }
  }

  async function sendMessage(event) {
    event.preventDefault();
    const content = inputEl.value.trim();
    if (!content) {
      showToast("消息内容不能为空");
      return;
    }
    sendBtn.disabled = true;
    try {
      const res = await fetch("/api/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 201) {
        hideToast();
        merge([data.message]);
        inputEl.value = "";
        updateCounter();
        toggleBanner(data.degraded);
        listEl.scrollTop = listEl.scrollHeight;
        inputEl.focus();
      } else if (res.status === 429) {
        showToast(`相同内容发送过于频繁，请 ${data.retry_after || 120} 秒后再试`);
      } else if (res.status === 401) {
        window.location.href = "/login";
      } else {
        showToast(data.error || "发送失败，请稍后重试");
      }
    } catch (err) {
      showToast("网络异常，消息未发送");
    } finally {
      sendBtn.disabled = false;
    }
  }

  async function loadOlder() {
    if (!state.hasMore || state.oldestSeq === null) return;
    loadOlderBtn.disabled = true;
    try {
      const res = await fetch(`/api/history?before_seq=${state.oldestSeq}&limit=20`);
      if (res.status === 401) {
        window.location.href = "/login";
        return;
      }
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showToast(data.error || "历史消息加载失败");
        return;
      }
      merge(data.messages);
      state.hasMore = Boolean(data.has_more);
      if (!state.hasMore) {
        hintEl.classList.remove("hidden");
        loadOlderBtn.disabled = true;
      }
      toggleBanner(data.degraded);
    } catch (err) {
      showToast("网络异常，无法加载历史消息");
    } finally {
      if (state.hasMore) loadOlderBtn.disabled = false;
    }
  }

  function updateCounter() {
    counterEl.textContent = `${inputEl.value.length}/500`;
  }

  function autoGrow() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 140) + "px";
    updateCounter();
  }

  inputEl.addEventListener("input", autoGrow);
  inputEl.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      formEl.requestSubmit();
    }
  });
  formEl.addEventListener("submit", sendMessage);
  loadOlderBtn.addEventListener("click", loadOlder);

  renderMessages();
  renderOnline(initial.online.users, initial.online.count);
  listEl.scrollTop = listEl.scrollHeight;
  setInterval(poll, 2000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) poll();
  });
  inputEl.focus();
})();
