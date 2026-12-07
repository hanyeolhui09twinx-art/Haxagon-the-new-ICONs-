/**
 * HAXAGON access token helper — shared by the Control Tower and the Learning ASI
 * review screen.
 *
 * Zero-config installs never need this: when the server has no
 * `HAXAGON_AUTH_TOKEN`, `getToken()` stays empty and requests look exactly as
 * they always did. When the server does require a token, the UI asks once,
 * keeps it in sessionStorage (or localStorage if the person ticks "이 기기에
 * 기억"), and attaches `Authorization: Bearer …` to every API call.
 *
 * The token is never logged and never sent anywhere except this origin's API.
 */
(function (global) {
  "use strict";

  var SESSION_KEY = "haxagon.token.session";
  var PERSIST_KEY = "haxagon.token.persistent";
  var listeners = [];
  var pendingPrompt = null;
  var dialog = null;
  var resolveDialog = null;

  function safeGet(storage, key) {
    try {
      return storage.getItem(key) || "";
    } catch (error) {
      return "";
    }
  }

  function safeSet(storage, key, value) {
    try {
      if (value) storage.setItem(key, value);
      else storage.removeItem(key);
    } catch (error) {
      /* private mode / quota: the in-memory value still works for this page */
    }
  }

  function getToken() {
    return safeGet(global.sessionStorage, SESSION_KEY) || safeGet(global.localStorage, PERSIST_KEY);
  }

  function isPersistent() {
    return Boolean(safeGet(global.localStorage, PERSIST_KEY));
  }

  function notify() {
    var token = getToken();
    listeners.forEach(function (listener) {
      try {
        listener(token);
      } catch (error) {
        /* a broken listener must not break authentication */
      }
    });
  }

  function setToken(token, remember) {
    var value = String(token || "").trim();
    if (/\s/.test(value)) {
      throw new Error("토큰에는 공백이 들어갈 수 없습니다.");
    }
    safeSet(global.sessionStorage, SESSION_KEY, value);
    safeSet(global.localStorage, PERSIST_KEY, remember && value ? value : "");
    notify();
    return value;
  }

  function clearToken() {
    safeSet(global.sessionStorage, SESSION_KEY, "");
    safeSet(global.localStorage, PERSIST_KEY, "");
    notify();
  }

  function headers(base) {
    var merged = Object.assign({}, base || {});
    var token = getToken();
    if (token) merged.Authorization = "Bearer " + token;
    return merged;
  }

  function onChange(listener) {
    listeners.push(listener);
    return function () {
      listeners = listeners.filter(function (item) {
        return item !== listener;
      });
    };
  }

  // ------------------------------------------------------------------ dialog
  function ensureDialog() {
    if (dialog) return dialog;
    dialog = document.createElement("dialog");
    dialog.className = "token-dialog";
    dialog.id = "haxagon-token-dialog";
    dialog.setAttribute("aria-labelledby", "haxagon-token-title");
    dialog.innerHTML =
      '<form method="dialog" class="token-form">' +
      '<h2 class="token-title" id="haxagon-token-title">접근 토큰</h2>' +
      '<p class="token-note" id="haxagon-token-note">이 서버는 접근 토큰을 요구합니다. 서버에 설정한 <code>HAXAGON_AUTH_TOKEN</code> 값을 입력해 주세요.</p>' +
      '<label class="field"><span>토큰</span>' +
      '<input type="password" id="haxagon-token-input" autocomplete="off" spellcheck="false" />' +
      "</label>" +
      '<label class="check token-remember"><input type="checkbox" id="haxagon-token-remember" /><span>이 기기에 기억 (다음에 다시 묻지 않음)</span></label>' +
      '<p class="token-error" id="haxagon-token-error" role="alert" hidden></p>' +
      '<div class="token-actions">' +
      '<button type="button" class="btn" id="haxagon-token-cancel">취소</button>' +
      '<button type="submit" class="btn btn-primary" id="haxagon-token-save">저장</button>' +
      "</div>" +
      "</form>";
    document.body.appendChild(dialog);

    var input = dialog.querySelector("#haxagon-token-input");
    var error = dialog.querySelector("#haxagon-token-error");

    dialog.querySelector("#haxagon-token-cancel").addEventListener("click", function () {
      dialog.close();
    });
    dialog.addEventListener("close", function () {
      if (!resolveDialog) return;
      var resolve = resolveDialog;
      resolveDialog = null;
      pendingPrompt = null;
      resolve(dialog.returnValue === "saved" ? getToken() : null);
    });
    dialog.querySelector("form").addEventListener("submit", function (event) {
      event.preventDefault();
      try {
        setToken(input.value, dialog.querySelector("#haxagon-token-remember").checked);
      } catch (problem) {
        error.hidden = false;
        error.textContent = problem.message;
        return;
      }
      error.hidden = true;
      input.value = "";
      dialog.returnValue = "saved";
      dialog.close();
    });
    return dialog;
  }

  /**
   * Ask for a token. Concurrent callers share one dialog.
   * Resolves with the saved token, or null when the person cancelled.
   */
  function promptToken(message) {
    if (pendingPrompt) return pendingPrompt;
    var box = ensureDialog();
    var note = box.querySelector("#haxagon-token-note");
    note.textContent =
      message ||
      "이 서버는 접근 토큰을 요구합니다. 서버에 설정한 HAXAGON_AUTH_TOKEN 값을 입력해 주세요.";
    pendingPrompt = new Promise(function (resolve) {
      resolveDialog = resolve;
      if (typeof box.showModal === "function") box.showModal();
      else resolve(null);
      var input = box.querySelector("#haxagon-token-input");
      if (input) window.setTimeout(function () { input.focus(); }, 30);
    });
    return pendingPrompt;
  }

  global.HaxagonAuth = {
    getToken: getToken,
    setToken: setToken,
    clearToken: clearToken,
    isPersistent: isPersistent,
    headers: headers,
    onChange: onChange,
    promptToken: promptToken
  };
})(window);
