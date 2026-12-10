document.addEventListener('DOMContentLoaded', () => {
  const csrf = document.querySelector('meta[name=csrf-token]')?.content;

  document.querySelectorAll('.toast').forEach(el => new bootstrap.Toast(el, {delay: 5000}).show());

  // responsive sidebar
  const sb = document.getElementById('sidebar'), bd = document.getElementById('backdrop');
  const toggle = () => { sb.classList.toggle('open'); bd.classList.toggle('show'); };
  document.getElementById('menuToggle')?.addEventListener('click', toggle);
  bd?.addEventListener('click', toggle);

  // show / hide password
  document.querySelectorAll('[data-toggle-password]').forEach(btn => btn.addEventListener('click', () => {
    const input = document.querySelector(btn.dataset.togglePassword);
    const show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    btn.querySelector('i').className = show ? 'bi bi-eye-slash' : 'bi bi-eye';
  }));

  // modals inside the page content: move them to <body> when opened so they sit above the backdrop
  document.addEventListener('show.bs.modal', e => {
    const m = e.target;
    if (m.closest('[data-modal-host]') && m.parentElement !== document.body) {
      m.dataset.movedToBody = '1';
      document.body.appendChild(m);
    }
  });
  // drop any modal left on <body> when the list is re-drawn live (their ids would otherwise be duplicated)
  const clearMovedModals = () => document.querySelectorAll('body > .modal[data-moved-to-body]').forEach(m => {
    bootstrap.Modal.getInstance(m)?.dispose(); m.remove();
  });

  // generic confirmation modal (delete / cancel / deactivate ...)
  const cm = document.getElementById('confirmModal');
  cm?.addEventListener('show.bs.modal', e => {
    const b = e.relatedTarget;
    cm.querySelector('form').action = b.dataset.action;
    cm.querySelector('.js-title').textContent = b.dataset.title || 'Please confirm';
    cm.querySelector('.js-msg').textContent = b.dataset.message || 'Are you sure?';
    const ok = cm.querySelector('.js-ok');
    ok.textContent = b.dataset.ok || 'Confirm';
    ok.className = 'btn ' + (b.dataset.variant || 'btn-danger');
  });
  const rm = document.getElementById('rejectModal');
  rm?.addEventListener('show.bs.modal', e => {
    rm.querySelector('form').action = e.relatedTarget.dataset.action;
    const sel = rm.querySelector('select[name=reason]'); if (sel) sel.selectedIndex = 0;      // start on "Select a reason"
  });
  // loading indicator on submit
  document.querySelectorAll('form[method=post]').forEach(f => f.addEventListener('submit', () => {
    const btn = f.querySelector('button[type=submit], button:not([type])');
    if (btn && !btn.dataset.noLoading) {
      setTimeout(() => { btn.disabled = true; btn.insertAdjacentHTML('afterbegin', '<span class="spinner-border spinner-border-sm me-1"></span>'); }, 0);
    }
  }));

  // mark a notification as read (dropdown links follow the link; list items just update in place).
  // Delegated, so it also works for items the live update adds later.
  document.addEventListener('click', async e => {
    const el = e.target.closest('.notif-item[data-read-url]');
    if (!el) return;
    const isLink = el.tagName === 'A';
    if (isLink) e.preventDefault();
    try { await fetch(el.dataset.readUrl, {method: 'POST', headers: {'X-CSRFToken': csrf}}); } catch (_) {}
    if (isLink) { location.href = el.href; }
    else { el.classList.remove('unread'); el.removeAttribute('data-read-url'); }
  });

  // ---------------- Live updates ----------------
  // Every few seconds the page asks the server "did anything change?". If so it refreshes itself
  // (no manual reload), pops up new notifications, and updates the bell.
  //   <main data-live="swap">   re-draws the page content in place (lists)
  //   <main data-live="reload"> reloads the page (dashboards with charts)
  //   <main data-live="event">  fires a "live:update" event (the reserve page refreshes its room tiles)
  const liveUrl = document.body.dataset.liveUrl;
  if (liveUrl) {
    const main = document.querySelector('main.content');
    const mode = main?.dataset.live || '';
    let seen = null, lastId = null, sinceMs = null, bellKey = null, busy = false;
    const popupQueue = []; let popupOpen = false;

    const userIsBusy = () => document.querySelector('.modal.show') ||
      (main && main.contains(document.activeElement) && /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName));

    function showToast(n) {
      const box = document.querySelector('.toast-container');
      if (!box) return;
      const color = {approved: 'success', rejected: 'danger', cancelled: 'secondary', reminder: 'warning'}[n.type] || 'primary';
      const el = document.createElement('div');
      el.className = 'toast border-0 text-bg-' + color; el.setAttribute('role', 'alert');
      const row = document.createElement('div'); row.className = 'd-flex';
      const body = document.createElement('div'); body.className = 'toast-body';
      const title = document.createElement('strong'); title.textContent = n.title;
      const msg = document.createElement('div'); msg.className = 'small'; msg.textContent = n.full || n.message;
      body.append(title, msg);
      if (n.url) { const a = document.createElement('a'); a.href = n.url; a.className = 'small fw-semibold text-reset'; a.textContent = 'Open'; body.append(a); }
      const x = document.createElement('button'); x.type = 'button';
      x.className = 'btn-close me-2 m-auto' + (color === 'warning' ? '' : ' btn-close-white'); x.setAttribute('data-bs-dismiss', 'toast');
      row.append(body, x); el.append(row); box.append(el);
      new bootstrap.Toast(el, {delay: n.type === 'reminder' ? 60000 : 8000}).show();      // exit warnings stay a minute
    }

    // Big confirmation card: shown when an administrator approves / rejects the request (or the system
    // auto-rejects a no-show), and again (once per browser session) when the Arrive button opens.
    // Big "almost time to exit" card with an Exit button.
    function showExitCard(p) {
      const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
      const row = (k, v) => { const r = mk('div', 'd-flex justify-content-between gap-3'); r.append(mk('span', 'text-muted', k), mk('strong', 'text-end', v)); return r; };
      const wrap = mk('div', 'modal fade'); wrap.tabIndex = -1;
      const dlg = mk('div', 'modal-dialog modal-dialog-centered'), content = mk('div', 'modal-content text-center border-0 shadow');
      const body = mk('div', 'modal-body p-4 p-md-5');
      const icon = mk('div', 'rounded-circle d-inline-flex align-items-center justify-content-center mb-3 bg-danger-subtle text-danger');
      icon.style.cssText = 'width:80px;height:80px'; icon.append(mk('i', 'bi bi-alarm-fill')); icon.firstChild.style.fontSize = '2.6rem';
      body.append(icon, mk('h4', 'fw-bold mb-1', 'Almost time to exit'),
        mk('p', 'text-muted mb-3', 'Your reservation ends at ' + p.end + ' (about ' + p.mins_left + ' min left). Please wrap up, tidy the room and take your belongings, then press Exit.'));
      const card = mk('div', 'text-start rounded-3 bg-light p-3 small mb-4');
      card.append(row('Room', p.room + ' · ' + p.building), row('Date', p.date), row('Time', p.time));
      body.append(card);
      const form = mk('form'); form.method = 'post'; form.action = p.check_out_url;
      const tok = mk('input'); tok.type = 'hidden'; tok.name = 'csrfmiddlewaretoken'; tok.value = csrf || '';
      const go = mk('button', 'btn btn-danger btn-lg w-100 fw-semibold', 'Exit');
      go.prepend(mk('i', 'bi bi-box-arrow-right me-2'));
      form.append(tok, go); body.append(form);
      const links = mk('div', 'd-flex justify-content-center mt-3');
      const close = mk('button', 'btn btn-link btn-sm text-muted p-0', 'Not yet'); close.type = 'button'; close.setAttribute('data-bs-dismiss', 'modal');
      links.append(close); body.append(links);
      content.append(body); dlg.append(content); wrap.append(dlg); document.body.append(wrap);
      wrap.addEventListener('hidden.bs.modal', () => { wrap.remove(); popupOpen = false; setTimeout(nextPopup, 300); });
      try { new bootstrap.Modal(wrap).show(); }
      catch (err) { console.error('Could not show the exit card:', err); wrap.remove(); popupOpen = false; }
    }

    function nextPopup() {
      if (popupOpen || !popupQueue.length) return;
      if (document.querySelector('.modal.show')) { setTimeout(nextPopup, 2000); return; }   // wait for any open window
      const p = popupQueue.shift(); popupOpen = true;
      if (p.kind === 'exit') { showExitCard(p); return; }
      const ok = p.status !== 'rejected';
      const mk = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; };
      const row = (k, v) => { const r = mk('div', 'd-flex justify-content-between gap-3'); r.append(mk('span', 'text-muted', k), mk('strong', 'text-end', v)); return r; };

      const wrap = mk('div', 'modal fade'); wrap.tabIndex = -1;
      const dlg = mk('div', 'modal-dialog modal-dialog-centered'), content = mk('div', 'modal-content text-center border-0 shadow');
      const body = mk('div', 'modal-body p-4 p-md-5');
      const icon = mk('div', 'rounded-circle d-inline-flex align-items-center justify-content-center mb-3 ' + (ok ? 'bg-success-subtle text-success' : 'bg-danger-subtle text-danger'));
      icon.style.cssText = 'width:80px;height:80px'; icon.append(mk('i', 'bi ' + (ok ? 'bi-check-circle-fill' : 'bi-x-circle-fill')));
      icon.firstChild.style.fontSize = '2.6rem';
      const title = !ok ? (p.auto ? 'Reservation auto-rejected' : 'Reservation rejected')
        : (p.kind === 'ready' ? 'Your reservation has started!' : 'Reservation approved!');
      const sub = !ok ? (p.auto ? 'You did not arrive within 10 minutes of the start time, so the reservation was rejected and the room was released.'
                                : 'The administrator could not approve your request.')
        : (p.kind === 'ready' ? 'Press Arrive once you are at the room. You have 10 minutes before the reservation is automatically rejected.'
                              : 'The administrator approved your request. Press Arrive when you reach the room. It opens at the start time.');
      body.append(icon, mk('h4', 'fw-bold mb-1', title), mk('p', 'text-muted mb-3', sub));
      const card = mk('div', 'text-start rounded-3 bg-light p-3 small mb-4');
      card.append(row('Room', p.room + ' · ' + p.building), row('Date', p.date), row('Time', p.time));
      if (!ok && p.reason) card.append(row('Reason', p.reason));
      body.append(card);

      if (ok) {                                           // the big green Arrive button
        const form = mk('form'); form.method = 'post'; form.action = p.check_in_url;
        const tok = mk('input'); tok.type = 'hidden'; tok.name = 'csrfmiddlewaretoken'; tok.value = csrf || '';
        const go = mk('button', 'btn btn-success btn-lg w-100 fw-semibold', 'Arrive');
        go.prepend(mk('i', 'bi bi-box-arrow-in-right me-2'));
        if (!p.can_check_in) go.disabled = true;
        form.append(tok, go); body.append(form);
        if (!p.can_check_in) body.append(mk('div', 'small text-muted mt-2', 'The Arrive button opens at ' + p.opens + '.'));
      }
      const links = mk('div', 'd-flex justify-content-center gap-3 mt-3');
      if (ok) { const rc = mk('a', 'small', 'View receipt'); rc.href = p.receipt_url; links.append(rc); }
      else { const my = mk('a', 'btn btn-navy px-4', 'My reservations'); my.href = p.mine_url; links.append(my); }
      const close = mk('button', 'btn btn-link btn-sm text-muted p-0', 'Close'); close.type = 'button'; close.setAttribute('data-bs-dismiss', 'modal');
      links.append(close); body.append(links);

      content.append(body); dlg.append(content); wrap.append(dlg); document.body.append(wrap);
      wrap.addEventListener('hidden.bs.modal', () => { wrap.remove(); popupOpen = false; setTimeout(nextPopup, 300); });
      try { new bootstrap.Modal(wrap).show(); }
      catch (err) { console.error('Could not show the reservation card:', err); wrap.remove(); popupOpen = false; }
    }

    // Quick Actions buttons re-open the Arrive / Exit card on demand
    document.addEventListener('click', e => {
      const b = e.target.closest('[data-reopen-card]');
      if (!b) return;
      try {
        const p = JSON.parse(document.getElementById('quickCards').textContent)[+b.dataset.reopenCard];
        if (p) { popupQueue.unshift(p); nextPopup(); }
      } catch (err) { console.error('Could not open the card:', err); }
    });

    function renderBell(d) {
      const btn = document.querySelector('.bell-btn'), menu = document.querySelector('.notif-menu');
      if (!btn || !menu) return;
      let badge = btn.querySelector('.bell-badge');
      if (d.unread > 0) {
        if (!badge) { badge = document.createElement('span'); badge.className = 'bell-badge'; btn.append(badge); }
        badge.textContent = d.unread > 9 ? '9+' : d.unread;
      } else if (badge) badge.remove();
      const foot = menu.querySelector('.notif-foot');
      menu.querySelectorAll('.notif-item, .notif-empty').forEach(n => n.remove());
      if (!d.recent.length) {
        const empty = document.createElement('div'); empty.className = 'notif-empty p-4 text-center text-muted small'; empty.textContent = 'No notifications yet.';
        menu.insertBefore(empty, foot); return;
      }
      d.recent.forEach(n => {
        const a = document.createElement('a'); a.href = foot.href; a.className = 'notif-item' + (n.unread ? ' unread' : '');
        if (n.unread) a.dataset.readUrl = n.read_url;
        const dot = document.createElement('span'); dot.className = 'notif-dot';
        const wrap = document.createElement('span'); wrap.className = 'notif-text';
        [['notif-title', n.title], ['notif-msg', n.message], ['notif-time', n.time]].forEach(([c, t]) => {
          const sp = document.createElement('span'); sp.className = c; sp.textContent = t; wrap.append(sp);
        });
        a.append(dot, wrap); menu.insertBefore(a, foot);
      });
    }

    async function swapMain() {
      const r = await fetch(location.href, {credentials: 'same-origin', headers: {'X-Requested-With': 'fetch'}});
      if (!r.ok || new URL(r.url).pathname !== location.pathname) return false;
      const fresh = new DOMParser().parseFromString(await r.text(), 'text/html').querySelector('main.content');
      if (!fresh) return false;
      clearMovedModals();
      main.innerHTML = fresh.innerHTML;
      return true;
    }

    async function poll() {
      if (busy || document.hidden) return;
      busy = true;
      try {
        const r = await fetch(liveUrl + (lastId !== null ? '?after=' + lastId + '&since=' + sinceMs : ''), {credentials: 'same-origin', headers: {'X-Requested-With': 'fetch'}});
        if (!r.ok) return;
        const d = await r.json();
        const popups = d.popups || [];
        const exitCard = (d.checkout_ready || []).length > 0;
        if (lastId !== null) (d.new || [])
          .filter(n => !(exitCard && n.title === 'Almost time to exit'))
          .filter(n => !(popups.length && (n.title === 'Reservation approved' || n.title === 'Reservation rejected' || n.title === 'Reservation auto-rejected')))   // the big card replaces these
          .forEach(showToast);
        const prompted = JSON.parse(sessionStorage.getItem('checkinPrompted') || '[]');
        popups.forEach(p => { popupQueue.push(p); if (p.can_check_in && !prompted.includes(p.id)) prompted.push(p.id); });
        (d.checkin_ready || []).forEach(p => {              // Arrive window just opened: remind once per session
          if (!prompted.includes(p.id)) { prompted.push(p.id); p.kind = 'ready'; popupQueue.push(p); }
        });
        const exitPrompted = JSON.parse(sessionStorage.getItem('checkoutPrompted') || '[]');
        (d.checkout_ready || []).forEach(p => {             // end time is close: pop up the Exit card once per session
          if (!exitPrompted.includes(p.id)) { exitPrompted.push(p.id); p.kind = 'exit'; popupQueue.push(p); }
        });
        try { sessionStorage.setItem('checkoutPrompted', JSON.stringify(exitPrompted)); } catch (_) {}
        try { sessionStorage.setItem('checkinPrompted', JSON.stringify(prompted)); } catch (_) {}
        nextPopup();
        lastId = d.last_id; sinceMs = d.server_ms;
        const key = d.unread + ':' + d.last_id;
        if (key !== bellKey) { renderBell(d); bellKey = key; }

        const token = mode === 'reload' ? d.v : d.v + '|' + d.t;      // swap/event pages also refresh each minute
        if (seen === null) { seen = token; return; }
        if (token === seen) return;
        if (mode === 'swap') { if (!userIsBusy() && await swapMain()) seen = token; }
        else if (mode === 'reload') { if (!userIsBusy()) { seen = token; location.reload(); } }
        else if (mode === 'event') { seen = token; document.dispatchEvent(new CustomEvent('live:update')); }
        else seen = token;
      } catch (_) { /* offline or signed out: try again next tick */ }
      finally { busy = false; }
    }
    setInterval(poll, 5000);
    poll();
    document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  }
});