function showToast(msg, type) {
  let container = document.getElementById('toast-container');
  if (!container) {
    container = document.createElement('div');
    container.id = 'toast-container';
    document.body.appendChild(container);
  }
  const t = document.createElement('div');
  t.className = 'toast ' + (type || 'success');
  t.innerHTML = '<span class="toast-msg">' + msg.replace(/</g,'&lt;') + '</span><button class="toast-close" onclick="this.parentElement.remove()">&times;</button>';
  container.appendChild(t);
  setTimeout(() => { t.classList.add('toast-out'); setTimeout(() => t.remove(), 300); }, 4000);
}

