const log = document.querySelector('#log'), form = document.querySelector('#compose');
const send = document.querySelector('#send'), error = document.querySelector('#error');
const statusLine = document.querySelector('#status');
let previous = '', busy = false, ready = false;
async function refresh() {
  try {
    const response = await fetch('/messages');
    if (response.status === 401) return location.replace('/');
    const data = await response.json();
    ready = data.ready;
    statusLine.textContent = ready ? 'Agent set up' : 'Start Switchboard in ChatGPT to enable messaging.';
    const state = JSON.stringify(data.messages);
    if (state !== previous) {
      const follow = log.scrollTop + log.clientHeight >= log.scrollHeight - 24;
      log.replaceChildren(...data.messages.map(({sender, text}) => {
        const row = document.createElement('article'), who = document.createElement('b');
        who.textContent = sender;
        if (sender === 'You') row.className = 'mine';
        row.append(who, document.createTextNode(text));
        return row;
      }));
      if (follow) log.scrollTop = log.scrollHeight;
      previous = state;
    }
  } catch {
    ready = false;
    statusLine.textContent = 'Reconnecting…';
  }
  send.disabled = busy || !ready;
  setTimeout(refresh, 1500);
}
form.onsubmit = async event => {
  event.preventDefault();
  if (busy || !ready) return;
  busy = send.disabled = true;
  error.textContent = '';
  try {
    const body = {text: form.elements.text.value.trim()};
    const file = form.elements.file.files[0];
    if (file) {
      if (file.size > 2097152) throw Error('File too large.');
      const reader = new FileReader();
      body.file = await new Promise((resolve, reject) => {
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(Error('Cannot read file.'));
        reader.readAsDataURL(file);
      });
    }
    const result = await fetch('/send', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    if (!result.ok) throw Error('Check your connection, message and file type or size.');
    form.reset();
  } catch (e) {
    error.textContent = ' ' + e.message;
  } finally {
    busy = false;
    send.disabled = !ready;
  }
};
refresh();
