const pageLoader = document.getElementById('pageLoader');
window.addEventListener('load', () => setTimeout(() => pageLoader?.classList.add('hidden'), 400));

function showMessage(id, msg, isError = false) {
  const el = document.getElementById(id);
  if (!el) return;
  el.textContent = msg;
  el.style.color = isError ? '#fecaca' : '#bbf7d0';
}

function isValidMobile(mobile) {
  return /^\d{10}$/.test(mobile);
}

function setupTabs() {
  const buttons = document.querySelectorAll('.tab-btn');
  buttons.forEach((btn) => {
    btn.addEventListener('click', () => {
      buttons.forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach((c) => c.classList.remove('active'));
      btn.classList.add('active');
      document.getElementById(btn.dataset.tab)?.classList.add('active');
    });
  });
}

function setupSidebarPanels() {
  const btns = document.querySelectorAll('.side-btn[data-panel]');
  btns.forEach((btn) => {
    btn.addEventListener('click', () => {
      btns.forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.panel').forEach((p) => p.classList.remove('active'));
      btn.classList.add('active');
      const panelId = btn.dataset.panel;
      document.getElementById(panelId)?.classList.add('active');

      if (panelId === 'itemsPanel') loadItems();
      if (panelId === 'myItemsPanel') loadMyItems();
      if (panelId === 'borrowReqPanel') loadBorrowRequests();
    });
  });
}

async function api(url, method = 'GET', body = null) {
  const opts = {
    method,
    headers: { 'Content-Type': 'application/json' },
    credentials: 'include',
  };
  if (body) opts.body = JSON.stringify(body);
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Request failed');
  return data;
}

function toggleWorkerFields() {
  const role = document.getElementById('regRole')?.value;
  const workerFields = document.getElementById('workerFields');
  if (!workerFields) return;
  workerFields.classList.toggle('hidden', role !== 'worker');
}

function detectLocation(latId, lngId) {
  if (!navigator.geolocation) {
    alert('Geolocation not supported in this browser.');
    return;
  }
  navigator.geolocation.getCurrentPosition(
    (position) => {
      document.getElementById(latId).value = position.coords.latitude;
      document.getElementById(lngId).value = position.coords.longitude;
    },
    () => alert('Unable to detect location. Please enter manually.')
  );
}

async function registerUser() {
  try {
    const role = document.getElementById('regRole').value;
    const mobile = document.getElementById('regMobile').value.trim();
    if (!isValidMobile(mobile)) throw new Error('Mobile number must be exactly 10 digits');

    const payload = {
      role,
      full_name: document.getElementById('regName').value.trim(),
      mobile,
      address: document.getElementById('regAddress').value.trim(),
      id_proof_number: document.getElementById('regIdProof').value.trim(),
      skill_category: document.getElementById('regSkill')?.value.trim(),
      experience_years: Number(document.getElementById('regExperience')?.value || 0),
      lat: Number(document.getElementById('regLat').value),
      lng: Number(document.getElementById('regLng').value),
    };

    Object.entries(payload).forEach(([key, val]) => {
      if (['skill_category', 'experience_years'].includes(key) && role !== 'worker') return;
      if (val === '' || val === null || Number.isNaN(val)) {
        throw new Error('All required fields must be filled');
      }
    });

    await api('/api/register', 'POST', payload);
    showMessage('authMessage', 'Registration successful. Please request OTP to login.');
  } catch (err) {
    showMessage('authMessage', err.message, true);
  }
}

async function requestOtp() {
  try {
    const mobile = document.getElementById('loginMobile').value.trim();
    if (!isValidMobile(mobile)) throw new Error('Enter a valid 10-digit mobile number');
    const data = await api('/api/login/request-otp', 'POST', { mobile });
    const otpText = data.generated_otp ? `Generated OTP: ${data.generated_otp}` : '';
    showMessage('authMessage', `${data.message}${otpText ? ' | ' + otpText : ''}`);
  } catch (err) {
    showMessage('authMessage', err.message, true);
  }
}

async function verifyOtp() {
  try {
    const mobile = document.getElementById('loginMobile').value.trim();
    const otp = document.getElementById('loginOtp').value.trim();
    if (!isValidMobile(mobile)) throw new Error('Enter valid 10-digit mobile');
    if (!otp) throw new Error('OTP is required');
    const data = await api('/api/login/verify-otp', 'POST', { mobile, otp });
    location.assign(data.redirect);
  } catch (err) {
    showMessage('authMessage', err.message, true);
  }
}

async function logoutUser() {
  await api('/logout', 'POST');
  const loginRoute = globalThis.APP_ROUTES?.login ?? '/login';
  location.assign(loginRoute);
}

function getBase64FromFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.readAsDataURL(file);
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
  });
}

function cardHtml(title, rows, actions = '') {
  return `
    <div class="card">
      <h4>${title}</h4>
      ${rows.map((r) => `<div>${r}</div>`).join('')}
      ${actions}
    </div>
  `;
}

const workerLocationTimers = {};
const userTrackingTimers = {};

function formatClockTime(ts) {
  if (!ts) return 'N/A';
  const d = new Date(ts * 1000);
  return d.toLocaleTimeString();
}

async function createItemListing() {
  const msgEl = document.getElementById('itemCreateMessage');
  if (msgEl) {
    msgEl.textContent = '';
  }

  try {
    const name = document.getElementById('itemName')?.value.trim();
    const category = document.getElementById('itemCategory')?.value.trim();
    const pricePerDay = Number(document.getElementById('itemPrice')?.value);
    const itemCondition = document.getElementById('itemCondition')?.value;
    const description = document.getElementById('itemDescription')?.value.trim();
    const lat = Number(document.getElementById('itemLat')?.value);
    const lng = Number(document.getElementById('itemLng')?.value);
    const file = document.getElementById('itemImage')?.files?.[0];

    if (!name || !category || !file || Number.isNaN(pricePerDay) || pricePerDay <= 0) {
      throw new Error('Item name, category, valid rent per day and image are required');
    }
    if (Number.isNaN(lat) || Number.isNaN(lng)) {
      throw new TypeError('Location is required. Use auto detect or enter lat/lng');
    }

    const itemImage = await getBase64FromFile(file);
    await api('/api/items', 'POST', {
      name,
      category,
      description,
      item_condition: itemCondition,
      price_per_day: pricePerDay,
      lat,
      lng,
      item_image: itemImage,
    });

    showMessage('itemCreateMessage', 'Item published successfully. It is now visible to nearby users.');

    loadMyItems();

    document.getElementById('itemName').value = '';
    document.getElementById('itemCategory').value = '';
    document.getElementById('itemPrice').value = '';
    document.getElementById('itemDescription').value = '';
    document.getElementById('itemImage').value = '';
  } catch (err) {
    showMessage('itemCreateMessage', err.message, true);
  }
}

async function getProfile() {
  return api('/api/profile');
}

async function loadItems() {
  const list = document.getElementById('itemsList');
  if (!list) return;
  list.innerHTML = 'Loading...';
  try {
    const profile = await getProfile();
    const { lat, lng } = profile.location;
    const items = await api(`/api/items?lat=${lat}&lng=${lng}`);

    if (!items.length) {
      list.innerHTML = '<div class="card">No nearby items found within 2 KM.</div>';
      return;
    }

    list.innerHTML = items.map((item) => cardHtml(
      item.name,
      [
        item.item_image ? `<img src="${item.item_image}" alt="${item.name}" class="item-image" />` : '',
        `<span class="badge">${item.category}</span><span class="badge">${item.distance_km} km</span>`,
        `Rating: ${item.rating} | Score: ${item.match_score}`,
        `Price/day: ₹${item.price_per_day} | Deposit: ₹${item.security_deposit}`,
        item.item_condition ? `Condition: ${item.item_condition}` : '',
        item.description ? `Details: ${item.description}` : '',
        `Availability: ${item.available ? 'Available' : 'Unavailable'}`,
      ],
      `
      <input id="date-${item.id}" type="date" />
      <input id="photo-${item.id}" type="file" accept="image/*" />
      <button class="animated-btn" onclick="borrowItem('${item.id}')">Request Borrow</button>
      `
    )).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function loadMyItems() {
  const list = document.getElementById('myItemsList');
  if (!list) return;
  list.innerHTML = 'Loading...';

  try {
    const items = await api('/api/items/mine');
    if (!items.length) {
      list.innerHTML = '<div class="card">Aapne abhi tak koi item list nahi kiya.</div>';
      return;
    }

    list.innerHTML = items.map((item) => cardHtml(
      item.name,
      [
        item.item_image ? `<img src="${item.item_image}" alt="${item.name}" class="item-image" />` : '',
        `<span class="badge">${item.category || 'General'}</span>`,
        `Price/day: ₹${item.price_per_day || 0}`,
        `Condition: ${item.item_condition || 'Not specified'}`,
        `Status: ${item.available ? 'Listed for rent' : 'Currently rented/unavailable'}`,
        item.description ? `Details: ${item.description}` : '',
      ],
      `<button class="animated-btn ghost" onclick="deleteMyItem('${item.id}')">Delete Item</button>`
    )).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function deleteMyItem(itemId) {
  try {
    await api(`/api/items/${itemId}`, 'DELETE');
    alert('Item deleted successfully.');
    loadMyItems();
    loadItems();
  } catch (err) {
    alert(err.message);
  }
}

async function borrowItem(itemId) {
  try {
    const returnDate = document.getElementById(`date-${itemId}`).value;
    const file = document.getElementById(`photo-${itemId}`).files[0];
    if (!returnDate || !file) throw new Error('Return date and before photo are required');

    const beforePhoto = await getBase64FromFile(file);
    const data = await api('/api/borrow/request', 'POST', {
      item_id: itemId,
      return_date: returnDate,
      before_photo: beforePhoto,
    });
    alert(`Borrow request sent.\n\nAgreement:\n${data.agreement}`);
    loadItems();
    loadBorrowRequests();
  } catch (err) {
    alert(err.message);
  }
}

function renderBuyChatMessages(messages, requestId) {
  if (!Array.isArray(messages) || !messages.length) {
    return `<div class="chat-empty">No chat messages yet for this rental.</div>`;
  }

  return messages.map((msg) => {
    const who = msg.sender_role === 'owner' ? 'Lender' : 'Borrower';
    const timeText = msg.ts ? new Date(msg.ts * 1000).toLocaleString() : '';
    return `
      <div class="chat-message-row">
        <strong>${who}</strong> (${msg.sender_mobile || 'N/A'})<br/>
        ${msg.message || ''}<br/>
        <span class="tiny">${timeText}</span>
      </div>
    `;
  }).join('');
}

async function enableBuyChat(requestId) {
  try {
    await api(`/api/borrow/request/${requestId}/buy-chat/enable`, 'POST');
    alert('Buy chat enabled. Ab borrower aapse purchase ke liye chat kar sakta hai.');
    loadBorrowRequests();
  } catch (err) {
    alert(err.message);
  }
}

async function sendBuyChatMessage(requestId) {
  try {
    const input = document.getElementById(`buy-chat-input-${requestId}`);
    const message = input?.value?.trim();
    if (!message) throw new Error('Message likhna zaruri hai');
    await api(`/api/borrow/request/${requestId}/chat`, 'POST', { message });
    if (input) input.value = '';
    loadBorrowRequests();
  } catch (err) {
    alert(err.message);
  }
}

async function completeBorrowRequest(requestId) {
  try {
    const file = document.getElementById(`borrow-after-${requestId}`)?.files?.[0];
    if (!file) throw new Error('After-return photo is required');

    const afterPhoto = await getBase64FromFile(file);
    const res = await api(`/api/borrow/complete/${requestId}`, 'POST', { after_photo: afterPhoto });
    alert(`Completed. AI Damage: ${res.damage_percent}% | ${res.damage_verdict}`);
    loadBorrowRequests();
  } catch (err) {
    alert(err.message);
  }
}

function aiDamageClass(percent) {
  const value = Number(percent || 0);
  if (value < 15) return 'ok';
  if (value < 35) return 'warn';
  return 'risk';
}

async function loadBorrowRequests() {
  const list = document.getElementById('borrowReqList');
  if (!list) return;
  list.innerHTML = 'Loading...';

  try {
    const requests = await api('/api/borrow/requests');
    if (!requests.length) {
      list.innerHTML = '<div class="card">No borrow requests found yet.</div>';
      return;
    }

    list.innerHTML = requests.map((r) => {
      const ai = r.damage_analysis || {};
      const damage = Number(ai.damage_percent || 0).toFixed(2);
      const verdict = ai.verdict || 'Pending completion';
      const factor = ai.factors || {};
      const who = r.viewer_type === 'owner' ? 'You are item owner' : 'You are borrower';

      const photoBlock = `
        <div class="borrow-photo-grid">
          <div>
            <div class="tiny">Before Photo</div>
            ${r.before_photo ? `<img src="${r.before_photo}" alt="Before" class="item-image" />` : '<div class="tiny">Not available</div>'}
          </div>
          <div>
            <div class="tiny">After Photo</div>
            ${r.after_photo ? `<img src="${r.after_photo}" alt="After" class="item-image" />` : '<div class="tiny">Not uploaded yet</div>'}
          </div>
        </div>
      `;

      const aiBlock = `
        <div class="damage-box ${aiDamageClass(damage)}">
          <strong>AI Damage: ${damage}%</strong><br/>
          Verdict: ${verdict}<br/>
          Pixel Diff: ${factor.pixel_diff_percent ?? 'N/A'}% | Edge Diff: ${factor.edge_diff_percent ?? 'N/A'}% | Histogram Diff: ${factor.hist_diff_percent ?? 'N/A'}%
        </div>
      `;

      const completeControls = r.viewer_type === 'borrower' && r.status !== 'completed'
        ? `
          <input id="borrow-after-${r.id}" type="file" accept="image/*" />
          <button class="animated-btn" onclick="completeBorrowRequest('${r.id}')">Upload After Photo + Verify Damage</button>
        `
        : '';

      const enableChatBtn = r.viewer_type === 'owner' && !r.buy_chat_enabled
        ? `<button class="animated-btn ghost" onclick="enableBuyChat('${r.id}')">Enable Buy Chat</button>`
        : '';

      const chatSection = r.buy_chat_enabled
        ? `
          <div class="chat-box">
            <div class="tiny">Buy Chat (Lender-Borrower private)</div>
            <div class="chat-messages">${renderBuyChatMessages(r.chat_messages, r.id)}</div>
            <div class="toolbar">
              <input id="buy-chat-input-${r.id}" type="text" placeholder="Type message about purchase..." />
              <button class="animated-btn" onclick="sendBuyChatMessage('${r.id}')">Send</button>
            </div>
          </div>
        `
        : '<div class="chat-box"><div class="tiny">Buy chat disabled. Sirf lender isse enable kar sakta hai.</div></div>';

      const agreement = r.agreement_text
        ? `<details><summary>View Digital Agreement</summary><pre class="agreement-text">${r.agreement_text}</pre></details>`
        : '';

      return cardHtml(
        `${r.item_name || 'Item'} (${r.status})`,
        [
          who,
          `Owner: ${r.owner_name || 'N/A'} (${r.owner_mobile || 'N/A'})`,
          `Borrower: ${r.borrower_name || 'N/A'} (${r.borrower_mobile || 'N/A'})`,
          `Return Date: ${r.return_date || 'N/A'} | Deposit: ₹${r.deposit || 0}`,
          photoBlock,
          aiBlock,
          chatSection,
          agreement,
        ],
        `${enableChatBtn}${completeControls}`
      );
    }).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function loadWorkers() {
  const list = document.getElementById('workersList');
  if (!list) return;
  list.innerHTML = 'Loading...';
  try {
    const profile = await getProfile();
    const { lat, lng } = profile.location;
    const skill = document.getElementById('skillFilter')?.value.trim() || '';
    const workers = await api(`/api/workers?lat=${lat}&lng=${lng}&skill=${encodeURIComponent(skill)}`);

    if (!workers.length) {
      list.innerHTML = '<div class="card">No workers nearby within 10 KM.</div>';
      return;
    }

    list.innerHTML = workers.map((w) => cardHtml(
      w.full_name,
      [
        `<span class="badge">${w.skill_category || 'General'}</span><span class="badge">${w.distance_km} km</span>`,
        `Rating: ${w.rating} (${w.ratings_count || 0} ratings) | Score: ${w.match_score} | Trust: ${w.trust_score}`,
        `Dynamic Price: ₹${w.dynamic_price} | Response: ${w.response_time_minutes} min`,
      ],
      `
      <textarea id="problem-${w.mobile}" placeholder="Describe your issue"></textarea>
      <input id="before-${w.mobile}" type="file" accept="image/*" />
      <button class="animated-btn" onclick="requestWorker('${w.mobile}')">Send Request</button>
      `
    )).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function requestWorker(workerMobile) {
  try {
    const profile = await getProfile();
    const problem = document.getElementById(`problem-${workerMobile}`).value.trim();
    const file = document.getElementById(`before-${workerMobile}`).files[0];
    if (!problem || !file) throw new Error('Problem description and before-work photo required');

    const beforePhoto = await getBase64FromFile(file);
    await api('/api/worker/request', 'POST', {
      worker_mobile: workerMobile,
      problem_description: problem,
      lat: profile.location.lat,
      lng: profile.location.lng,
      before_photo: beforePhoto,
    });
    alert('Worker request sent successfully.');
  } catch (err) {
    alert(err.message);
  }
}

async function loadMyWorkerRequests() {
  const list = document.getElementById('myWorkerReqList');
  if (!list) return;
  list.innerHTML = 'Loading...';

  try {
    const requests = await api('/api/user/my-worker-requests');
    const activeRequests = requests.filter((r) => r.status !== 'completed');

    if (!activeRequests.length) {
      list.innerHTML = '<div class="card">No active requests. Completed requests are in History.</div>';
      return;
    }

    list.innerHTML = activeRequests.map((r) => {
      const contactText = r.worker_contact ? 'Contact: ' + r.worker_contact : '';
      const title = r.worker_name + ' (' + r.status + ')';
      const problemText = 'Problem: ' + r.problem_description;
      const priceText = 'Estimated Price: ₹' + r.estimated_price;
      const otpText = r.completion_otp_for_user ? `Completion OTP (share with worker after work): ${r.completion_otp_for_user}` : '';
      const trackControls = r.status === 'accepted' ? `
        <div class="toolbar">
          <button class="animated-btn ghost" onclick="startUserTracking('${r.id}')">Start Live Tracking</button>
          <button class="animated-btn ghost" onclick="stopUserTracking('${r.id}')">Stop Tracking</button>
        </div>
        <div class="track-box" id="track-${r.id}">Tracking not started.</div>
      ` : '<div class="track-box">Tracking starts after worker accepts request.</div>';
      return cardHtml(
      title,
      [
        problemText,
        priceText,
        contactText,
        otpText,
      ],
      trackControls
    );
    }).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function loadMyWorkerHistory() {
  const list = document.getElementById('myWorkerHistoryList');
  if (!list) return;
  list.innerHTML = 'Loading...';

  try {
    const requests = await api('/api/user/my-worker-requests');
    const historyRequests = requests.filter((r) => r.status === 'completed');

    if (!historyRequests.length) {
      list.innerHTML = '<div class="card">No completed requests yet.</div>';
      return;
    }

    list.innerHTML = historyRequests.map((r) => {
      const title = r.worker_name + ' (completed)';
      const ratingText = r.user_rating ? `Your Rating: ${r.user_rating}/5` : 'Your Rating: Not submitted';
      const ratingControls = r.user_rating == null
        ? `
          <div class="toolbar">
            <input id="rating-${r.id}" type="number" min="1" max="5" step="0.5" placeholder="Rate 1 to 5" />
          </div>
          <textarea id="rating-comment-${r.id}" placeholder="Optional review"></textarea>
          <button class="animated-btn" onclick="submitWorkerRating('${r.id}')">Submit Rating</button>
        `
        : '';

      return cardHtml(
        title,
        [
          `Problem: ${r.problem_description}`,
          `Final Price: ₹${r.estimated_price}`,
          ratingText,
          r.rating_comment ? `Review: ${r.rating_comment}` : '',
        ],
        ratingControls
      );
    }).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function trackRequest(requestId) {
  try {
    const data = await api(`/api/tracking/${requestId}`);
    const route = Array.isArray(data.route) ? data.route : [];
    const latest = route.length ? route[route.length - 1] : null;
    const panel = document.getElementById(`track-${requestId}`);

    const statusText = `Status: ${data.status || 'unknown'}`;
    const currentText = latest
      ? `Worker: ${latest.lat}, ${latest.lng} (updated ${formatClockTime(latest.ts)})`
      : 'Worker location unavailable';
    const etaText = `ETA: ${data.eta_minutes ?? 'N/A'} min`;
    const pointsText = `Points captured: ${route.length}`;

    if (panel) {
      panel.innerHTML = `${statusText}<br/>${currentText}<br/>${etaText}<br/>${pointsText}`;
      return;
    }

    alert(`${statusText}\n${currentText}\n${etaText}\n${pointsText}`);
  } catch (err) {
    const panel = document.getElementById(`track-${requestId}`);
    if (panel) {
      panel.textContent = err.message;
      return;
    }
    alert(err.message);
  }
}

function startUserTracking(requestId) {
  stopUserTracking(requestId);
  trackRequest(requestId);
  userTrackingTimers[requestId] = setInterval(() => {
    trackRequest(requestId);
  }, 10000);
}

function stopUserTracking(requestId) {
  if (userTrackingTimers[requestId]) {
    clearInterval(userTrackingTimers[requestId]);
    delete userTrackingTimers[requestId];
  }
}

async function submitWorkerRating(requestId) {
  try {
    const rating = Number(document.getElementById(`rating-${requestId}`)?.value);
    const ratingComment = document.getElementById(`rating-comment-${requestId}`)?.value.trim() || '';
    if (Number.isNaN(rating) || rating < 1 || rating > 5) {
      throw new Error('Please provide a valid rating between 1 and 5');
    }

    const res = await api(`/api/worker/request/${requestId}/rate`, 'POST', {
      rating,
      rating_comment: ratingComment,
    });

    alert(`${res.message}. Worker avg rating: ${res.worker_avg_rating} (${res.worker_ratings_count} ratings)`);
    loadMyWorkerRequests();
    loadWorkers();
  } catch (err) {
    alert(err.message);
  }
}

async function loadWorkerIncoming() {
  const list = document.getElementById('incomingReqList');
  if (!list) return;
  list.innerHTML = 'Loading...';
  try {
    const requests = await api('/api/worker/my-requests');
    const activeRequests = requests.filter((r) => r.status === 'pending' || r.status === 'accepted');
    if (!activeRequests.length) {
      list.innerHTML = '<div class="card">No active requests. Completed work is in History.</div>';
      return;
    }

    list.innerHTML = activeRequests.map((r) => {
      const pendingActions = `
      <div class="toolbar">
        <button class="animated-btn" onclick="workerDecision('${r.id}', 'accepted')">Accept</button>
        <button class="animated-btn ghost" onclick="workerDecision('${r.id}', 'rejected')">Reject</button>
      </div>
      <div class="track-box">Accept karte hi user ko completion OTP generate ho jayega.</div>
      `;

      const acceptedActions = `
      <div class="toolbar">
        <button class="animated-btn ghost" onclick="startWorkerLiveLocation('${r.id}')">Start Live Location</button>
        <button class="animated-btn ghost" onclick="stopWorkerLiveLocation('${r.id}')">Stop Live Location</button>
      </div>
      <div class="track-box" id="worker-track-${r.id}">Live location updates are stopped.</div>
      <input id="complete-otp-${r.id}" type="text" maxlength="6" placeholder="Enter completion OTP from user" />
      <input id="after-${r.id}" type="file" accept="image/*" />
      <button class="animated-btn" onclick="workerComplete('${r.id}')">Upload After-Work & Complete</button>
      `;

      return cardHtml(
        `${r.user_mobile} (${r.status})`,
        [
          `Problem: ${r.problem_description}`,
          `Estimated Price: ₹${r.estimated_price}`,
        ],
        r.status === 'accepted' ? acceptedActions : pendingActions
      );
    }).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function loadWorkerHistory() {
  const list = document.getElementById('workerHistoryList');
  if (!list) return;
  list.innerHTML = 'Loading...';

  try {
    const requests = await api('/api/worker/my-requests');
    const historyRequests = requests.filter((r) => r.status === 'completed');

    if (!historyRequests.length) {
      list.innerHTML = '<div class="card">No completed work history yet.</div>';
      return;
    }

    list.innerHTML = historyRequests.map((r) => cardHtml(
      `${r.user_mobile} (completed)`,
      [
        `Problem: ${r.problem_description}`,
        `Final Price: ₹${r.estimated_price}`,
        r.user_rating ? `User Rating: ${r.user_rating}/5` : 'User Rating: Not submitted yet',
        r.rating_comment ? `Review: ${r.rating_comment}` : '',
      ],
      ''
    )).join('');
  } catch (err) {
    list.innerHTML = `<div class="card">${err.message}</div>`;
  }
}

async function workerDecision(requestId, decision) {
  try {
    await api(`/api/worker/request/${requestId}/decision`, 'POST', { decision });
    alert(`Request ${decision}`);
    loadWorkerIncoming();
  } catch (err) {
    alert(err.message);
  }
}

async function workerComplete(requestId) {
  try {
    const file = document.getElementById(`after-${requestId}`).files[0];
    const completionOtp = document.getElementById(`complete-otp-${requestId}`)?.value.trim();
    if (!file) throw new Error('After-work photo is required');
    if (!completionOtp) throw new Error('Completion OTP is required from user');
    const afterPhoto = await getBase64FromFile(file);
    await api(`/api/worker/request/${requestId}/complete`, 'POST', { after_photo: afterPhoto, completion_otp: completionOtp });
    stopWorkerLiveLocation(requestId);
    alert('Marked complete.');
    loadWorkerIncoming();
  } catch (err) {
    alert(err.message);
  }
}

async function sendWorkerLocationUpdate(requestId) {
  const panel = document.getElementById(`worker-track-${requestId}`);
  if (!navigator.geolocation) {
    if (panel) panel.textContent = 'Geolocation not supported in this browser.';
    return;
  }

  navigator.geolocation.getCurrentPosition(
    async (position) => {
      const lat = position.coords.latitude;
      const lng = position.coords.longitude;
      try {
        await api(`/api/worker/request/${requestId}/location`, 'POST', { lat, lng });
        if (panel) panel.textContent = `Live location sent: ${lat.toFixed(6)}, ${lng.toFixed(6)} at ${new Date().toLocaleTimeString()}`;
      } catch (err) {
        if (panel) panel.textContent = err.message;
      }
    },
    (error) => {
      if (panel) panel.textContent = `Location error: ${error.message}`;
    },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 0 }
  );
}

function startWorkerLiveLocation(requestId) {
  stopWorkerLiveLocation(requestId);
  sendWorkerLocationUpdate(requestId);
  workerLocationTimers[requestId] = setInterval(() => {
    sendWorkerLocationUpdate(requestId);
  }, 10000);
}

function stopWorkerLiveLocation(requestId) {
  if (workerLocationTimers[requestId]) {
    clearInterval(workerLocationTimers[requestId]);
    delete workerLocationTimers[requestId];
  }
  const panel = document.getElementById(`worker-track-${requestId}`);
  if (panel) panel.textContent = 'Live location updates are stopped.';
}

let chartRefs = [];
function clearCharts() {
  chartRefs.forEach((c) => c.destroy());
  chartRefs = [];
}

async function loadAnalytics() {
  try {
    const data = await api('/api/analytics');
    clearCharts();

    const heatmapLabels = Object.keys(data.heatmap || {});
    const heatmapValues = Object.values(data.heatmap || {});

    const itemLabels = (data.most_demanded_items || []).map((x) => x[0]);
    const itemValues = (data.most_demanded_items || []).map((x) => x[1]);

    const workerLabels = (data.busiest_workers || []).map((x) => x[0]);
    const workerValues = (data.busiest_workers || []).map((x) => x[1]);

    const trend = data.daily_borrow_counts || [];

    const mk = (id, type, labels, values, label) => {
      const el = document.getElementById(id);
      if (!el) return;
      const c = new Chart(el, {
        type,
        data: {
          labels,
          datasets: [{
            label,
            data: values,
            backgroundColor: 'rgba(34,211,238,.45)',
            borderColor: 'rgba(56,189,248,1)',
            borderWidth: 1.6,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { labels: { color: '#e2e8f0' } } },
          scales: {
            x: { ticks: { color: '#cbd5e1' } },
            y: { ticks: { color: '#cbd5e1' }, beginAtZero: true },
          },
        },
      });
      chartRefs.push(c);
    };

    mk('heatmapChart', 'bar', heatmapLabels, heatmapValues, 'Area Demand');
    mk('itemDemandChart', 'bar', itemLabels, itemValues, 'Most Demanded Items');
    mk('workerBusyChart', 'bar', workerLabels, workerValues, 'Busiest Workers');
    mk('trendChart', 'line', ['D1','D2','D3','D4','D5','D6','D7'], trend, 'Borrow Trend (7 Days)');

    const predictionText = document.getElementById('predictionText');
    if (predictionText) {
      predictionText.textContent = `AI Demand Prediction (next day): ${data.predicted_next_day_demand} borrow requests`;
    }
  } catch (err) {
    alert(err.message);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  setupTabs();
  setupSidebarPanels();
});
