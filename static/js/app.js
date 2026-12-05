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
  rm?.addEventListener('show.bs.modal', e => { rm.querySelector('form').action = e.relatedTarget.dataset.action; });

  // loading indicator on submit
  document.querySelectorAll('form[method=post]').forEach(f => f.addEventListener('submit', () => {
    const btn = f.querySelector('button[type=submit], button:not([type])');
    if (btn && !btn.dataset.noLoading) {
      setTimeout(() => { btn.disabled = true; btn.insertAdjacentHTML('afterbegin', '<span class="spinner-border spinner-border-sm me-1"></span>'); }, 0);
    }
  }));

  // mark a notification as read (dropdown links follow the link; list items just update in place)
  document.querySelectorAll('.notif-item[data-read-url]').forEach(el => el.addEventListener('click', async e => {
    const isLink = el.tagName === 'A';
    if (isLink) e.preventDefault();
    try { await fetch(el.dataset.readUrl, {method: 'POST', headers: {'X-CSRFToken': csrf}}); } catch (_) {}
    if (isLink) { location.href = el.href; }
    else { el.classList.remove('unread'); el.removeAttribute('data-read-url'); }
  }));
});