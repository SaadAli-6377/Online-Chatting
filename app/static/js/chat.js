(() => {
    const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
    const currentUser = window.CURRENT_USER;
  
    const state = {
      conversations: [],
      activeConvId: null,
      typingUsers: {}, // { convId: { userId: username } }
      typingTimeout: null,
    };
  
    // DOM Elements
    const appShell = document.getElementById('app-shell');
    const convListEl = document.getElementById('conversation-list');
    const userSearchSection = document.getElementById('user-search-section');
    const userSearchList = document.getElementById('user-search-list');
    const globalSearchInput = document.getElementById('global-search');
    const clearSearchBtn = document.getElementById('clear-search');
  
    const emptyStateEl = document.getElementById('empty-state');
    const activeChatEl = document.getElementById('active-chat');
    const chatHeaderAvatar = document.getElementById('chat-header-avatar');
    const chatHeaderDot = document.getElementById('chat-header-dot');
    const chatHeaderTitle = document.getElementById('chat-header-title');
    const chatHeaderSub = document.getElementById('chat-header-sub');
    const openGroupInfoBtn = document.getElementById('open-group-info-btn');
  
    const messagesContainer = document.getElementById('messages-container');
    const typingBar = document.getElementById('typing-bar');
    const typingText = document.getElementById('typing-text');
    const messageForm = document.getElementById('message-form');
    const messageInput = document.getElementById('message-input');
  
    // Helper: Safe HTML escaping
    function escapeHtml(str) {
      const div = document.createElement('div');
      div.textContent = str ?? '';
      return div.innerHTML;
    }
  
    function formatTime(isoStr) {
      if (!isoStr) return '';
      const d = new Date(isoStr);
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
  
    function renderAvatarHtml(title, avatarUrl, isGroup = false) {
      if (avatarUrl) {
        return `<img src="${escapeHtml(avatarUrl)}" alt="${escapeHtml(title)}" />`;
      }
      if (isGroup) return '#';
      return escapeHtml((title || '?')[0].toUpperCase());
    }
  
    function receiptHtml(status) {
      if (status === 'read') return `<span class="receipt-icon read" title="Read">✓✓</span>`;
      if (status === 'delivered') return `<span class="receipt-icon" title="Delivered">✓✓</span>`;
      return `<span class="receipt-icon" title="Sent">✓</span>`;
    }
  
    async function apiFetch(url, options = {}) {
      const headers = options.headers || {};
      headers['X-CSRFToken'] = csrfToken;
      if (!(options.body instanceof FormData) && !headers['Content-Type']) {
        headers['Content-Type'] = 'application/json';
      }
      const res = await fetch(url, { ...options, headers });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Request failed');
      return data;
    }
  
    // ================= SOCKET.IO =================
    const socket = io();
  
    socket.on('connect', () => {
      loadConversations();
    });
  
    socket.on('new_message', (msg) => {
      if (msg.conversation_id === state.activeConvId) {
        appendMessageBubble(msg);
        scrollToBottom();
        if (msg.sender_id !== currentUser.id) {
          socket.emit('mark_read', { conversation_id: msg.conversation_id });
        }
      }
    });
  
    socket.on('conversation_updated', (updatedConv) => {
      socket.emit('join_conversation', { conversation_id: updatedConv.id });
      const idx = state.conversations.findIndex((c) => c.id === updatedConv.id);
      if (idx > -1) state.conversations[idx] = updatedConv;
      else state.conversations.unshift(updatedConv);
  
      state.conversations.sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at));
      renderConversations();
  
      if (updatedConv.id === state.activeConvId) {
        updateChatHeader(updatedConv);
      }
    });
  
    socket.on('removed_from_conversation', ({ conversation_id }) => {
      state.conversations = state.conversations.filter((c) => c.id !== conversation_id);
      renderConversations();
      if (state.activeConvId === conversation_id) {
        state.activeConvId = null;
        activeChatEl.classList.add('hidden');
        emptyStateEl.classList.remove('hidden');
        appShell.classList.remove('mobile-chat-open');
      }
    });
  
    socket.on('user_presence', ({ user_id, is_online }) => {
      state.conversations.forEach((c) => {
        if (!c.is_group && c.other_user_id === user_id) {
          c.is_online = is_online;
          c.subtitle = is_online ? 'Online' : 'Offline';
        }
        c.members.forEach((m) => {
          if (m.id === user_id) m.is_online = is_online;
        });
        if (c.is_group) {
          c.is_online = c.members.some((m) => m.is_online && m.id !== currentUser.id);
        }
      });
      renderConversations();
  
      const active = state.conversations.find((c) => c.id === state.activeConvId);
      if (active) updateChatHeader(active);
    });
  
    socket.on('user_typing', ({ conversation_id, user_id, username, is_typing }) => {
      if (!state.typingUsers[conversation_id]) state.typingUsers[conversation_id] = {};
      if (is_typing) state.typingUsers[conversation_id][user_id] = username;
      else delete state.typingUsers[conversation_id][user_id];
  
      if (conversation_id === state.activeConvId) {
        renderTypingIndicator(conversation_id);
      }
    });
  
    socket.on('messages_delivered', ({ conversation_id, message_ids }) => {
      if (conversation_id !== state.activeConvId) return;
      message_ids.forEach((id) => {
        const el = document.querySelector(`.msg-row[data-msg-id="${id}"] .msg-receipt`);
        if (el && !el.querySelector('.read')) el.innerHTML = receiptHtml('delivered');
      });
    });
  
    socket.on('messages_read', ({ conversation_id, message_ids }) => {
      if (conversation_id !== state.activeConvId) return;
      message_ids.forEach((id) => {
        const el = document.querySelector(`.msg-row[data-msg-id="${id}"] .msg-receipt`);
        if (el) el.innerHTML = receiptHtml('read');
      });
    });
  
    // ================= CONVERSATIONS & MESSAGES =================
    async function loadConversations() {
      const data = await apiFetch('/api/conversations');
      state.conversations = data.conversations;
      renderConversations();
    }
  
    function renderConversations(filterText = '') {
      const q = filterText.trim().toLowerCase();
      const filtered = q
        ? state.conversations.filter((c) => c.title.toLowerCase().includes(q))
        : state.conversations;
  
      if (!filtered.length) {
        convListEl.innerHTML = `<div class="muted-text" style="padding:14px;">No conversations yet. Search for a user above to start chatting!</div>`;
        return;
      }
  
      convListEl.innerHTML = filtered
        .map((c) => {
          const isActive = c.id === state.activeConvId;
          const preview = c.last_message
            ? `${c.last_message.sender_id === currentUser.id ? 'You: ' : ''}${c.last_message.content}`
            : 'No messages yet';
          const timeStr = c.last_message ? formatTime(c.last_message.created_at) : '';
          const badge =
            c.unread_count > 0 && !isActive
              ? `<span class="unread-badge">${c.unread_count}</span>`
              : '';
  
          return `
            <div class="conv-item ${isActive ? 'active' : ''}" data-conv-id="${c.id}">
              <div class="avatar-wrap">
                <div class="avatar ${c.is_group ? 'group-avatar' : ''}">
                  ${renderAvatarHtml(c.title, c.avatar_url, c.is_group)}
                </div>
                <span class="status-dot ${c.is_online ? 'online' : ''}"></span>
              </div>
              <div class="conv-body">
                <div class="conv-top">
                  <span class="conv-title">${escapeHtml(c.title)}</span>
                  <span class="conv-time">${escapeHtml(timeStr)}</span>
                </div>
                <div class="conv-bottom">
                  <span class="conv-preview">${escapeHtml(preview)}</span>
                  ${badge}
                </div>
              </div>
            </div>
          `;
        })
        .join('');
  
      convListEl.querySelectorAll('.conv-item').forEach((el) => {
        el.addEventListener('click', () => openConversation(Number(el.dataset.convId)));
      });
    }
  
    function updateChatHeader(conv) {
      chatHeaderTitle.textContent = conv.title;
      chatHeaderAvatar.className = `avatar ${conv.is_group ? 'group-avatar' : ''}`;
      chatHeaderAvatar.innerHTML = renderAvatarHtml(conv.title, conv.avatar_url, conv.is_group);
  
      chatHeaderDot.className = `status-dot ${conv.is_online ? 'online' : ''}`;
      chatHeaderSub.textContent = conv.is_group
        ? `${conv.members.length} members`
        : conv.is_online
        ? 'Online'
        : 'Offline';
      chatHeaderSub.className = `chat-header-sub ${!conv.is_group && conv.is_online ? 'online-text' : ''}`;
  
      if (conv.is_group) openGroupInfoBtn.classList.remove('hidden');
      else openGroupInfoBtn.classList.add('hidden');
    }
  
    async function openConversation(convId) {
      state.activeConvId = convId;
      const conv = state.conversations.find((c) => c.id === convId);
      if (!conv) return;
  
      conv.unread_count = 0;
      renderConversations(globalSearchInput.value);
  
      emptyStateEl.classList.add('hidden');
      activeChatEl.classList.remove('hidden');
      appShell.classList.add('mobile-chat-open');
  
      updateChatHeader(conv);
      renderTypingIndicator(convId);
      messagesContainer.innerHTML = `<div class="muted-text" style="margin:auto;">Loading history...</div>`;
  
      const data = await apiFetch(`/api/conversations/${convId}/messages`);
      messagesContainer.innerHTML = '';
      data.messages.forEach((m) => appendMessageBubble(m, conv.is_group));
      scrollToBottom();
      messageInput.focus();
    }
  
    function appendMessageBubble(msg, forceGroup = null) {
      // Prevent duplicates
      if (document.querySelector(`.msg-row[data-msg-id="${msg.id}"]`)) return;
  
      if (msg.msg_type === 'system') {
        const sysEl = document.createElement('div');
        sysEl.className = 'system-msg';
        sysEl.textContent = msg.content;
        messagesContainer.appendChild(sysEl);
        return;
      }
  
      const conv = state.conversations.find((c) => c.id === msg.conversation_id);
      const isGroup = forceGroup !== null ? forceGroup : conv?.is_group;
      const isMine = msg.sender_id === currentUser.id;
  
      const row = document.createElement('div');
      row.className = `msg-row ${isMine ? 'sent' : 'received'}`;
      row.dataset.msgId = msg.id;
  
      const senderLabel =
        !isMine && isGroup ? `<div class="msg-sender-name">${escapeHtml(msg.sender_username)}</div>` : '';
  
      const receipt = isMine ? `<span class="msg-receipt">${receiptHtml(msg.status)}</span>` : '';
  
      row.innerHTML = `
        ${senderLabel}
        <div class="msg-bubble">
          <div>${escapeHtml(msg.content)}</div>
          <div class="msg-meta">
            <span>${formatTime(msg.created_at)}</span>
            ${receipt}
          </div>
        </div>
      `;
      messagesContainer.appendChild(row);
    }
  
    function renderTypingIndicator(convId) {
      const names = Object.values(state.typingUsers[convId] || {});
      if (!names.length) {
        typingBar.classList.add('hidden');
        return;
      }
      typingText.textContent =
        names.length === 1 ? `${names[0]} is typing...` : `${names.join(', ')} are typing...`;
      typingBar.classList.remove('hidden');
    }
  
    function scrollToBottom() {
      messagesContainer.scrollTop = messagesContainer.scrollHeight;
    }
  
    // Send Message
    messageForm.addEventListener('submit', (e) => {
      e.preventDefault();
      const content = messageInput.value.trim();
      if (!content || !state.activeConvId) return;
  
      socket.emit('send_message', {
        conversation_id: state.activeConvId,
        content,
      });
      socket.emit('typing', { conversation_id: state.activeConvId, is_typing: false });
      messageInput.value = '';
    });
  
    // Typing Events
    messageInput.addEventListener('input', () => {
      if (!state.activeConvId) return;
      socket.emit('typing', { conversation_id: state.activeConvId, is_typing: true });
      clearTimeout(state.typingTimeout);
      state.typingTimeout = setTimeout(() => {
        socket.emit('typing', { conversation_id: state.activeConvId, is_typing: false });
      }, 1400);
    });
  
    // ================= USER & CONVERSATION SEARCH =================
    let searchDebounce = null;
    globalSearchInput.addEventListener('input', () => {
      const q = globalSearchInput.value.trim();
      clearSearchBtn.classList.toggle('hidden', !q);
      renderConversations(q);
  
      clearTimeout(searchDebounce);
      if (!q) {
        userSearchSection.classList.add('hidden');
        return;
      }
  
      searchDebounce = setTimeout(async () => {
        const data = await apiFetch(`/api/users/search?q=${encodeURIComponent(q)}`);
        userSearchSection.classList.remove('hidden');
        if (!data.users.length) {
          userSearchList.innerHTML = `<div class="muted-text" style="padding:8px 10px;">No users found.</div>`;
          return;
        }
        userSearchList.innerHTML = data.users
          .map(
            (u) => `
            <div class="conv-item" data-user-id="${u.id}">
              <div class="avatar-wrap">
                <div class="avatar">${renderAvatarHtml(u.username, u.avatar_url)}</div>
                <span class="status-dot ${u.is_online ? 'online' : ''}"></span>
              </div>
              <div class="conv-body">
                <div class="conv-title">${escapeHtml(u.username)}</div>
                <div class="conv-preview">${escapeHtml(u.bio || 'Click to start chat')}</div>
              </div>
            </div>
          `
          )
          .join('');
  
        userSearchList.querySelectorAll('.conv-item').forEach((el) => {
          el.addEventListener('click', async () => {
            const res = await apiFetch('/api/conversations/private', {
              method: 'POST',
              body: JSON.stringify({ user_id: Number(el.dataset.userId) }),
            });
            globalSearchInput.value = '';
            clearSearchBtn.classList.add('hidden');
            userSearchSection.classList.add('hidden');
  
            await loadConversations();
            socket.emit('join_conversation', { conversation_id: res.conversation.id });
            openConversation(res.conversation.id);
          });
        });
      }, 220);
    });
  
    clearSearchBtn.addEventListener('click', () => {
      globalSearchInput.value = '';
      clearSearchBtn.classList.add('hidden');
      userSearchSection.classList.add('hidden');
      renderConversations();
    });
  
    // ================= MODALS (PROFILE, GROUP CREATE, GROUP INFO) =================
    document.querySelectorAll('.close-modal').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.getElementById(btn.dataset.target).classList.add('hidden');
      });
    });
  
    // Profile Modal
    document.getElementById('open-profile-modal').addEventListener('click', () => {
      document.getElementById('profile-modal').classList.remove('hidden');
    });
  
    document.getElementById('profile-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const formData = new FormData(e.target);
      try {
        const data = await apiFetch('/api/profile', { method: 'POST', body: formData });
        document.getElementById('my-bio').textContent = data.user.bio;
        if (data.user.avatar_url) {
          document.getElementById('my-avatar').innerHTML = `<img src="${escapeHtml(data.user.avatar_url)}" alt="" />`;
        }
        document.getElementById('profile-modal').classList.add('hidden');
      } catch (err) {
        alert(err.message);
      }
    });
  
    // Create Group Modal
    document.getElementById('open-group-modal').addEventListener('click', async () => {
      const picker = document.getElementById('group-member-picker');
      picker.innerHTML = `<div class="muted-text" style="padding:8px;">Loading users...</div>`;
      document.getElementById('group-modal').classList.remove('hidden');
  
      const data = await apiFetch('/api/users/search?q=');
      if (!data.users.length) {
        picker.innerHTML = `<div class="muted-text" style="padding:8px;">No other registered users available.</div>`;
        return;
      }
      picker.innerHTML = data.users
        .map(
          (u) => `
          <label class="picker-row">
            <span>${escapeHtml(u.username)}</span>
            <input type="checkbox" value="${u.id}" />
          </label>
        `
        )
        .join('');
    });
  
    document.getElementById('create-group-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const checked = Array.from(
        document.querySelectorAll('#group-member-picker input[type="checkbox"]:checked')
      ).map((cb) => Number(cb.value));
  
      try {
        const data = await apiFetch('/api/conversations/group', {
          method: 'POST',
          body: JSON.stringify({
            name: document.getElementById('group-name-input').value,
            description: document.getElementById('group-desc-input').value,
            member_ids: checked,
          }),
        });
        e.target.reset();
        document.getElementById('group-modal').classList.add('hidden');
        await loadConversations();
        openConversation(data.conversation.id);
      } catch (err) {
        alert(err.message);
      }
    });
  
    // Group Info & Member Management
    openGroupInfoBtn.addEventListener('click', async () => {
      const conv = state.conversations.find((c) => c.id === state.activeConvId);
      if (!conv || !conv.is_group) return;
  
      document.getElementById('info-group-title').textContent = conv.title;
      document.getElementById('info-group-desc').textContent =
        conv.description || 'No group description provided.';
  
      const isAdmin = conv.my_role === 'admin';
      const addSection = document.getElementById('add-member-section');
      addSection.classList.toggle('hidden', !isAdmin);
  
      if (isAdmin) {
        const allUsers = await apiFetch('/api/users/search?q=');
        const existingIds = new Set(conv.members.map((m) => m.id));
        const candidates = allUsers.users.filter((u) => !existingIds.has(u.id));
        const selectEl = document.getElementById('add-member-select');
        selectEl.innerHTML = candidates.length
          ? candidates.map((u) => `<option value="${u.id}">${escapeHtml(u.username)}</option>`).join('')
          : `<option value="">All users already in group</option>`;
      }
  
      const listEl = document.getElementById('info-members-list');
      listEl.innerHTML = conv.members
        .map((m) => {
          const canRemove = isAdmin && m.id !== currentUser.id;
          return `
            <div class="picker-row">
              <span>
                <strong>${escapeHtml(m.username)}</strong>
                <small style="color:var(--text-muted);">(${escapeHtml(m.role)})</small>
              </span>
              ${
                canRemove
                  ? `<button type="button" class="btn-danger remove-member-btn" data-uid="${m.id}" style="padding:4px 10px;font-size:0.78rem;">Remove</button>`
                  : ''
              }
            </div>
          `;
        })
        .join('');
  
      listEl.querySelectorAll('.remove-member-btn').forEach((btn) => {
        btn.addEventListener('click', async () => {
          try {
            await apiFetch(`/api/conversations/${conv.id}/members/${btn.dataset.uid}`, {
              method: 'DELETE',
            });
            document.getElementById('group-info-modal').classList.add('hidden');
          } catch (err) {
            alert(err.message);
          }
        });
      });
  
      document.getElementById('group-info-modal').classList.remove('hidden');
    });
  
    document.getElementById('confirm-add-member').addEventListener('click', async () => {
      const uid = document.getElementById('add-member-select').value;
      if (!uid || !state.activeConvId) return;
      try {
        await apiFetch(`/api/conversations/${state.activeConvId}/members`, {
          method: 'POST',
          body: JSON.stringify({ user_id: Number(uid) }),
        });
        document.getElementById('group-info-modal').classList.add('hidden');
      } catch (err) {
        alert(err.message);
      }
    });
  
    document.getElementById('leave-group-btn').addEventListener('click', async () => {
      if (!state.activeConvId) return;
      try {
        await apiFetch(`/api/conversations/${state.activeConvId}/members/${currentUser.id}`, {
          method: 'DELETE',
        });
        document.getElementById('group-info-modal').classList.add('hidden');
      } catch (err) {
        alert(err.message);
      }
    });
  
    // Mobile Back & Logout
    document.getElementById('mobile-back-btn').addEventListener('click', () => {
      appShell.classList.remove('mobile-chat-open');
    });
  
    document.getElementById('logout-btn').addEventListener('click', async () => {
      await apiFetch('/api/auth/logout', { method: 'POST' });
      window.location.href = '/auth';
    });
  })();