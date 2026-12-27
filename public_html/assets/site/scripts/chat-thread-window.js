(function () {
  "use strict";

  /*
   * Which part of the open thread has been confirmed by the server.
   * The cursor moves only with sync answers: sending a message must not skip messages of others that
   * arrived just before it. The fingerprint tells the server when to resend the window, so edits,
   * deletions, reactions and votes also reach a thread that is already open.
   */
  function create(context) {
    var state = context.state;
    var messagesEl = context.messagesEl;
    var messageList = context.messageList;
    var removeMessageFromDom = context.removeMessageFromDom;

    function whole(value) {
      var number = Math.floor(Number(value));
      return Number.isFinite(number) && number > 0 ? number : 0;
    }

    function current(conversationId) {
      var known = state.threadWindow;
      if (known && known.conversationId === conversationId) return known;
      return { conversationId: conversationId, cursor: whole(state.lastMessageId), from: whole(state.oldestMessageId), version: "" };
    }

    function reset() {
      state.threadWindow = null;
    }

    function addRequestParams(payload, conversationId, older) {
      if (payload.full === "1" && !older) return payload;
      if (conversationId !== state.activeConversationId || !state.messages.size) {
        if (!older) payload.sinceId = "0";
        return payload;
      }
      var known = current(conversationId);
      if (!older) payload.sinceId = String(known.cursor);
      if (known.from && known.cursor) {
        payload.windowFrom = String(known.from);
        payload.windowTo = String(known.cursor);
        payload.windowVersion = known.version;
      }
      return payload;
    }

    function accept(page, conversationId, older) {
      if (!page || page.windowVersion == null) {
        reset();
        return;
      }
      var known = current(conversationId);
      state.threadWindow = {
        conversationId: conversationId,
        cursor: older ? known.cursor : whole(page.latestMessageId),
        from: whole(page.windowFrom),
        version: String(page.windowVersion || "")
      };
    }

    /** Keeps only messages that differ from what is on screen and removes the ones that are gone. */
    function reconcile(messages, page) {
      if (!page || page.windowRefresh !== true) return messages;
      var from = whole(page.windowFrom);
      // When the newest message is the deleted one, the server's tail is already below it: include what was confirmed before.
      // Messages above both are local sends that are not confirmed yet.
      var known = state.threadWindow;
      var confirmed = known && known.conversationId === state.activeConversationId ? whole(known.cursor) : 0;
      var latest = Math.max(whole(page.latestMessageId), confirmed);
      var alive = new Set(messages.map(function (message) { return message.id; }));
      Array.from(state.messages.keys()).forEach(function (id) {
        if (id >= from && id <= latest && !alive.has(id)) removeMessageFromDom(id);
      });
      return messages.filter(function (message) {
        var shown = state.messages.get(message.id);
        return !shown || JSON.stringify(shown) !== JSON.stringify(message);
      });
    }

    /** A message of someone else can arrive after a newer one of mine: put late rows in their place. */
    function restoreOrder(ids) {
      if (!messagesEl || !ids.length) return;
      var ordered = messageList();
      var late = new Set(ids);
      for (var index = ordered.length - 2; index >= 0; index--) {
        if (!late.has(ordered[index].id)) continue;
        var row = messagesEl.querySelector('.msg-item[data-mid="' + ordered[index].id + '"]');
        var next = messagesEl.querySelector('.msg-item[data-mid="' + ordered[index + 1].id + '"]');
        if (row && next && (row.compareDocumentPosition(next) & 4) === 0) messagesEl.insertBefore(row, next);
      }
    }

    /** What stays in the composer after a send: only what was typed meanwhile. */
    function remainingDraft(value, sentText) {
      var text = String(value || "");
      if (text.trim() === sentText) return "";
      var start = text.replace(/^\s+/, "");
      return sentText && start.indexOf(sentText) === 0 ? start.slice(sentText.length).replace(/^\s+/, "") : text;
    }

    return {
      reset: reset,
      addRequestParams: addRequestParams,
      accept: accept,
      reconcile: reconcile,
      restoreOrder: restoreOrder,
      remainingDraft: remainingDraft
    };
  }

  window.Dent1402ChatThreadWindow = Object.freeze({ create: create });
})();
